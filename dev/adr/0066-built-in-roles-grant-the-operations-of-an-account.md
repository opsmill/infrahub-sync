# 66. Built-in roles grant the operations of an account

**Status**: Accepted
**Date**: 2026-12-07
**Source**: `dev/specs/034-delegate-account-roles/spec.md` (FR-01 to FR-10, SC-01 to SC-05),
`dev/specs/034-delegate-account-roles/contracts/authorization.md`,
`dev/specs/034-delegate-account-roles/data-model.md`, `dev/specs/034-delegate-account-roles/acceptance.md`

Partly supersedes [ADR 0049](0049-sign-in-uses-local-accounts-and-the-environment-defines-admin.md),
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

- **A fixed set of built-in roles.** The roles are Viewer, Configuration Manager, Adapter Manager,
  Credential Manager, Planner, Approver, Applier and Account Manager. Each role grants a fixed set of
  permissions (`infrahub_sync/account_roles.py`). An account holds any combination of roles and the
  permissions of all of them together. There are no custom roles, no groups of accounts and no role
  limited to one configuration.
- **Roles apply to the whole instance.** A Planner plans any configuration; an Approver approves
  the plan of another account; an Applier applies it. The account that performs each action is
  recorded separately.
- **The administrator level stays.** An administrator holds every permission. Some operations need
  the administrator level whatever the roles: setting that level, deciding a role request,
  completing a sign-in handoff, listing events, removing an adapter version and managing adapter
  sources.
- **Every signed-in account views adapters.** Every human account holds the permissions to view
  the adapters, their versions, their history and their build jobs, with or without a role, as before
  roles existed. An account with no role can otherwise use only its own sign-in, identity, password
  and API tokens.
- **The `worker` account holds no role and no permission.** Its own routes, which release stored
  credential values for a run in progress and the token of an adapter source for a build, keep
  their own authentication.
- **The roles of the account are read at each request.** A change applies from the next request of
  an existing session or API token. A write admitted before a revocation finishes; a queued write,
  a resume and each schedule start check the roles of the account responsible at that moment.
- **An Account Manager delegates only what they hold.** An Account Manager grants or revokes a role
  they hold on another account that holds nothing they lack. Any other change, or a change to their
  own roles, becomes a request that an administrator other than the requester and the account
  changed decides. When an Account Manager set the account's password, a grant beyond that
  manager's roles waits for a handoff by an administrator, which sets a new password and ends every
  session and API token.
- **Upgrade gives existing accounts Viewer once.** Each existing account that is not an
  administrator receives Viewer once, recorded by a marker, so a later removal of Viewer stays after
  a restart. New accounts start with no role.
- **A schedule names its operation.** A `plan` schedule needs Planner and a `sync` schedule needs
  Applier. The owner is the account that enabled it last; when the owner lacks the role at a start,
  the schedule pauses with the reason `permission-lost` before the start creates a run.

## Consequences

- An operator assigns the least access each person needs, and the records name who planned,
  approved and applied each run.
- On upgrade, accounts that could plan and apply lose that access until an administrator or an
  Account Manager grants Planner, Approver or Applier.
- A Configuration Manager chooses the address each stored credential is sent to, so the role is
  trusted with the use of every stored credential, though it never receives a value.
- A first `apply` or `sync` refused when the worker claims it ends the run as `abandoned`, and a
  new plan is needed; a refused resume leaves the run `interrupted`, and an Applier can resume it.

## Alternatives considered

**Custom roles or a policy language.** Rejected for this release: a fixed catalog is enough for the
jobs the specification names, and it keeps the checks and their tests finite.

**Groups of accounts, as Infrahub assigns roles.** Rejected for this release: direct assignment fits
the number of accounts of one Sync instance.

**Roles limited to one configuration.** Rejected for this release; every role applies to the whole
instance.
