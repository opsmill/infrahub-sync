# 66. Built-in roles grant the operations of an account

**Status**: Accepted; amended by [ADR 0071](0071-plan-approval-is-removed.md), [ADR 0067](0067-adapters-are-installed-from-git-and-stored-in-the-product-store.md) and [ADR 0068](0068-the-last-installed-version-is-active-and-a-release-migrates-its-pinned-adapters.md)
**Date**: 2026-12-07, amended 2026-12-08 (see [Amendment, 2026-12-08](#amendment-2026-12-08-plan-approval-is-removed)) and 2026-12-16 (see [Amendment, 2026-12-16](#amendment-2026-12-16-no-activation-and-no-adapter-source-token-for-a-worker))
**Source**: `dev/specs/034-delegate-account-roles/spec.md` (FR-01 to FR-10, SC-01 to SC-05),
`dev/specs/034-delegate-account-roles/contracts/authorization.md`,
`dev/specs/034-delegate-account-roles/data-model.md`, `dev/specs/034-delegate-account-roles/acceptance.md`

Amends [ADR 0049](0049-sign-in-uses-local-accounts-and-the-environment-defines-admin.md),
[ADR 0054](0054-a-package-can-be-validated-before-it-is-registered.md),
[ADR 0062](0062-an-adapter-has-one-active-version-with-history-and-activation.md) and
[ADR 0063](0063-a-worker-builds-an-adapter-from-source-and-no-project-code-runs.md) on who may perform
an operation. What each operation does is unchanged.

## Context

An account had two levels: administrator or not. An administrator registered configurations,
installed adapters, managed stored credentials and accounts, and took schedules over. Every other
account could plan, approve and apply its own runs. A team that splits the work, for example one
person who maintains configurations, another who installs adapters and a third who applies plans,
had to make each of them an administrator, which also gave each of them every other operation.

## Decision

- **Every human account views and runs syncs.** Every account except `worker`, with or without a
  role, views everything that is not the value of a stored credential: configurations and their
  versions, runs, saved plans, results, logs, artifacts, schedules, adapters with their versions
  and history, the names and fields of stored credentials, and events. It plans, verifies,
  approves (its own plan included), syncs, applies, resumes and cancels the runs of every account,
  and creates and manages plan schedules and write schedules. The account that performs each
  action is recorded.
- **Four built-in roles add management.** The roles are Configuration Manager, Adapter Manager,
  Credential Manager and Account Manager. Each role adds a fixed set of permissions
  (`infrahub_sync/account_roles.py`): registering configurations and adding versions, installing
  and activating adapter versions, creating, changing and deleting stored credentials, and managing
  ordinary accounts and their roles. An account holds any combination of roles. There are no custom
  roles, no groups of accounts and no role limited to one configuration.
- **The administrator level stays.** An administrator holds every permission. Some operations need
  the administrator level whatever the roles: setting that level, deciding a role request,
  completing a sign-in handoff, removing an adapter version and managing adapter sources.
- **The `worker` account holds no role and no permission.** Its own routes, which release stored
  credential values for a run in progress and the token of an adapter source for a build, keep
  their own authentication.
- **The roles of the account are read at each request.** A change applies from the next request of
  an existing session or API token.
- **A write is tied to an active account.** A write admitted before its account is disabled
  finishes. A queued write, a resume and each schedule start check that the account responsible at
  that moment is still active, neither disabled nor deleted.
- **An Account Manager delegates only what they hold.** An Account Manager grants or revokes a role
  they hold on another account that is active, is not an administrator and is not defined by the
  environment. The other roles of that account do not matter. Any other change, or a change to their
  own roles, becomes a request that an administrator other than the requester and the account
  changed decides. When an Account Manager set the account's password, a grant waits for a handoff
  by an administrator if the account would then hold a role that the manager who set its password, or
  any manager who set it earlier, lacks. The handoff
  sets a new password and ends every session and API token.
- **An Account Manager changes and resets only accounts that hold nothing they lack.** Disabling,
  enabling, deleting, unlocking, setting the password, and listing or deleting the API tokens of an
  account are open to an Account Manager only for another account that is not an administrator, is
  not defined by the environment, and whose roles grant nothing the Account Manager lacks.
- **No upgrade migration.** Viewing and running syncs need no role, so no account loses access on
  upgrade. Every account starts with no role, and a role change persists across restarts.
- **A schedule names its operation.** A `plan` schedule saves a plan and writes nothing; a `sync`
  schedule plans and writes. The owner is the account that enabled it last. When the owner is
  disabled or deleted at a start, the schedule stops with the reason `owner-not-found` before the
  start creates a run, and any other account can take it over.

## Consequences

- A team can give the management of configurations, adapters, stored credentials and accounts to
  different people without making them administrators, and the records name who planned, approved
  and applied each run.
- No account loses access on upgrade. Accounts that could act only on their own runs before can
  act on the runs of every account after.
- Roles do not separate planning, approving and applying: any account can approve its own plan.
  A separation of these steps is left to a later rework of approval.
- A Configuration Manager chooses the address each stored credential is sent to, so the role is
  trusted with the use of every stored credential, though it never receives a value.
- A first `apply` or `sync` refused when the worker claims it ends the run as `abandoned`, and a
  new plan is needed; a refused resume leaves the run `interrupted`, and another active account can
  resume it.

## Alternatives considered

**Custom roles or a policy language.** Rejected for this release: a fixed catalog is enough for the
jobs the specification names, and it keeps the checks and their tests finite.

**Groups of accounts, as Infrahub assigns roles.** Rejected for this release: direct assignment fits
the number of accounts of one Sync instance.

**Roles limited to one configuration.** Rejected for this release; every role applies to the whole
instance.

## Amendment, 2026-12-08: plan approval is removed

[ADR 0071](0071-plan-approval-is-removed.md) removes plan approval from Infrahub Sync. No role or account approves a plan; the separation of planning, approving and applying no longer applies. The body above is unchanged; where it describes plan approval, this amendment takes precedence.

## Amendment, 2026-12-16: no activation and no adapter source token for a worker

Two operations that the body above names no longer exist:

- **Activating a kept adapter version.** [ADR 0068](0068-the-last-installed-version-is-active-and-a-release-migrates-its-pinned-adapters.md) makes the version installed most recently the active
  version, and no command or route activates an earlier version. The Adapter Manager role adds the
  install of an adapter version only.
- **The worker route that released the token of an adapter source for a build.** [ADR 0067](0067-adapters-are-installed-from-git-and-stored-in-the-product-store.md) removes the
  build worker: the Sync API fetches the source itself, and the token of an adapter source never
  leaves the Sync API. The routes of the `worker` account release stored credential values for a run
  in progress and for a destination check, and return the states of the earlier proposed changes of a
  schedule (`infrahub_sync/service/credential_routes.py`).

The body above is unchanged.
