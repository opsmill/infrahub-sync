# Delegate Sync management through built-in account roles

**Feature branch** `034-delegate-account-roles`
**Created** 2026-12-04
**Amended** 2026-12-07: the role catalog is cut to four management roles. Viewing and running syncs
are for every account. Viewer, Planner, Approver and Applier are removed, with the one-time Viewer
migration, the pause of a schedule whose owner lost a role, and the per-operation view of schedules.
The approval system will be reworked separately.
**Status** Amended after implementation

## User scenarios and testing

### US1 — Publish a configuration without being an administrator (P1)

An administrator delegates configuration work across the instance. Alice can keep imports current without waiting for an administrator to publish each revision.

1. Given Alice has only Configuration Manager, when she validates and registers NetBox and Nautobot packages and publishes new versions, both succeed and identify her as registrant. She chooses the installed adapter, endpoint, credential reference and mappings in each package.
2. Given the same account, when Alice tries to rotate the selected secret or install an adapter, Sync refuses each action.
3. Given any account, with or without a role, when it signs in, it can inspect configurations, plans, run results, schedules, adapters, the names and fields of stored credentials, and events, and it can plan, approve and apply runs.

### US2 — Delegate software and secrets independently (P2)

Given Ravi has only Adapter Manager and Jo only Credential Manager, when Ravi installs or updates an adapter and Jo creates or rotates a credential, both succeed. When either attempts the other's operation or publishes a package, Sync refuses. Assigning both roles allows both jobs. Credential management never displays a stored secret.

### US3 — Hand off a run (P2)

Given three colleagues with no role, when the first creates a plan, the second approves its checksum and the third applies it, all three can complete their step across account ownership. A person can approve their own plan. Any account can cancel the running stage of another account's run.

### US4 — Delegate rights without granting oneself more authority (P2)

Given Sam is an Account Manager, when Sam grants a role they hold to another account, the grant takes effect immediately. When Sam requests a role they lack for an existing or newly created teammate, it takes effect only after a different administrator approves that exact grant. When Sam requests any change to their own roles, only an administrator can execute it. Account recovery must preserve this boundary.

### US5 — Keep unattended work tied to an active account (P2)

Given an account enables a write schedule, when that account is disabled or deleted before the next start, the schedule stops with the reason `owner-not-found` before any destination write. Another account can take it over under its own identity. Given a write is already running when its account is disabled, it may finish. A queued write, and a manual or automatic resume, check again that the responsible account is active.

### Edge cases

- A token minted before a role is revoked and an existing browser session both lose that role on their next request. A deleted account name reused later does not inherit grants or pending requests.
- Concurrent approval, revocation, retries and account disablement must produce a single explainable outcome. A refused operation must leave protected data and work queues untouched.
- An account manager cannot obtain another person's privileged access through credential reset, token management, account creation options, or a change to the protected administrator or worker.
- The worker's ability to retrieve an in-use secret remains specific to its service identity and run. Human administrator authority covers all human roles.

## Requirements

| ID | Required behavior |
| --- | --- |
| FR-01 | Assign any combination of the built-in roles Configuration Manager, Adapter Manager, Credential Manager and Account Manager directly to human accounts. Administrator has every human right. Every human account, with or without a role, views everything that is not a secret value and runs syncs. Use permissions consistently across supported clients. |
| FR-02 | Every human account can inspect configurations, plans, artifacts intended for operators, run results, logs, schedules, adapters, stored credential names and fields, and events across accounts. |
| FR-03 | Configuration Manager can validate packages, register configurations and publish versions, choose installed adapters, addresses and credential references, and change mappings using the current format. Preserve actor attribution. |
| FR-04 | Adapter Manager can install and update adapter software. Credential Manager can administer stored credentials, including rotation. Retain secret masking, worker-only release and deletion-in-use checks. |
| FR-05 | Every human account can plan, verify, approve, sync, apply, resume and cancel, on any account's run, and manage plan and write schedules. Preserve checksum, verification, site approval and destination safeguards. Approving a plan needs the apply permission, for as long as Sync keeps plan approval; there is no separate approve permission. |
| FR-06 | Account Manager manages ordinary accounts and rights. Direct grants require possession of the role. Elevated grants require a separately identified administrator. Only an administrator changes a manager's own roles or appoints an administrator. Preserve protected system accounts and prevent privileged sign-in through recovery. |
| FR-07 | Enforce current roles on the next request regardless of sign-in method. Let an active write finish after its account is disabled. Check that the responsible account is active on each fresh write admission and on manual or automatic resume. |
| FR-08 | A schedule records the account that enabled it last. At each start, a schedule whose owner is disabled or deleted stops with `owner-not-found` before work starts, and another account can take it over under its own account. A schedule saves a plan only (`plan`) or plans and writes (`sync`). |
| FR-09 | On upgrade, no account loses access: viewing and running syncs need no role. Administrators and the worker identity are preserved. Roles start empty, and role changes persist across restarts. |
| FR-10 | Show account names and effective rights. Record changes to rights, elevated grant decisions, acting accounts, and authorization refusals without secret values. Distinguish a pending grant from an effective one. |

### Key entities

An account holds role assignments. A built-in role grants management operations throughout one Sync instance. A grant request identifies the requester, intended recipient, requested role and decision. A schedule identifies the account responsible for its next start. A run records who performed each action.

## Success criteria

- **SC-01** One configuration manager publishes versions of two configurations with zero administrator interventions after assignment and zero permitted destination writes.
- **SC-02** Three accounts with no role complete one plan, approval and apply, each performing one step.
- **SC-03** Zero accounts lose access to viewing or running syncs on upgrade. Every denied management operation in the role acceptance matrix is refused through each supported client that exposes it.
- **SC-04** After a role is revoked, the first session request and token request requiring that role are refused. After an account is disabled, its scheduled start is refused, an active write finishes, and a later resume needs an active account.
- **SC-05** Across direct, self and elevated grant scenarios, zero elevated grants take effect without an independent administrator decision.

## Assumptions and scope

No custom roles, account groups, per-configuration access, named connections or external identity provider. The existing accounts and authentication mechanisms remain authoritative. Adapter software operations integrate with the registered-adapters feature; build jobs are not part of this feature, because spec 031 moves to adapters installed from Git. Configuration Manager is a trusted role because its holder chooses where configured credentials are used. Operators can assign multiple roles to the same person. Roles that limit viewing or running syncs, and a rework of approval, may be added later.

## Additional acceptance cases from critique

- Given an account enables a nightly plan schedule, when it starts, Sync creates a saved plan and zero destination branches, writes or proposed changes. Changing it into a write schedule requires a suitable write target.
- Given a write is queued and its account is disabled before a worker starts it, Sync refuses the queued write before destination access. Once a worker has started the write stage, disabling the account does not interrupt that stage.
- Given an Account Manager supplied a teammate's initial or reset credentials, when a grant would give the teammate rights beyond that manager's, approval must also establish independent control of the teammate's sign-in. Earlier passwords, tokens and sessions cannot exercise the new right. The administrator and recipient can tell when secure handoff is required.
