# 49. Sign-in uses local accounts in the product store, and the environment defines the `admin` account

**Status**: Accepted; amended by [ADR 0066](0066-built-in-roles-grant-the-operations-of-an-account.md)
**Date**: 2026-11-18, amended 2026-12-07 (see [Amendment, 2026-12-07](#amendment-2026-12-07-an-account-manager-manages-accounts))
**Source**: `dev/specs/archive/022-local-accounts/spec.md` (decisions D-1 to D-5 and D-9,
FR-020 to FR-023, Assumptions), `dev/specs/archive/022-local-accounts/research.md` (R2 to R6,
R9, R10), `dev/specs/archive/022-local-accounts/plan.md` (Risks, Complexity Tracking)

## Context

The Sync API resolved each request from the variable `INFRAHUB_SYNC_SERVICE_BEARER_TOKENS`, a
list of names and tokens in the environment of `sync-api`. To add a person, remove a person or
replace a lost token, an operator edited a deployment file and restarted the service. Each token
was written in that file in clear text, and a person signed in with no password.

A team needs to add and remove people without a change to the deployment, to give a script its
own token, and to recover access when every other administrator is locked out.

## Decision

- **Accounts are stored in the product store.** Four tables hold them: `accounts`,
  `account_tokens`, `account_sessions` and `sign_in_attempts`. An account has a name, a
  password, a level (administrator or not) and a state (active or disabled). An administrator
  creates, disables, enables and deletes accounts through the Sync API and the CLI.
- **The environment defines the `admin` account.** `INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD` is
  required and has 12 to 1,024 characters of valid UTF-8 text. `INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN` is optional, has
  at least 16 printable ASCII characters with no space at either end, and must not start with
  `ifs_pat_` or `ifs_ses_`.
    - At each start, `sync-api` makes the row `admin` match these variables in one transaction:
      it creates the row when it is missing, stores a new password hash and deletes the sessions
      of `admin` when the password changed, sets or deletes the one token that the environment
      manages, and deletes the failed sign-ins counted for `admin`. On PostgreSQL the
      transaction takes the advisory lock of schema initialization, so two processes that start
      together do not conflict.
    - The process then removes the password variable from its own environment, so the password
      is in no list of secret values that a free-text check compares a `reason` with.
    - Every account route that changes the password, the tokens, the level or the state of
      `admin`, or deletes it, refuses with `409 environment-managed-account`. The route that ends
      the refusal after repeated failed sign-ins (`unlock`) accepts `admin`. To rotate the
      password or to recover access, an operator edits the variable and restarts `sync-api`.
- **A request presents a bearer value.** Each request keeps the header
  `Authorization: Bearer <value>`. The value is one of two kinds:
    - an API token: `ifs_pat_` and 32 random bytes for a token that an account creates for
      itself, valid until it expires or is deleted, or the value of
      `INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN`, which has neither prefix, for `admin`;
    - a session token (`ifs_ses_` and 32 random bytes), which a sign-in with a password
      returns, and which ends at sign-out, after `INFRAHUB_SYNC_SESSION_IDLE_SECONDS` without
      use (default 28,800 seconds, 8 hours), when the account is disabled or deleted, and when
      its password changes (except the session that made the change).

  The store holds only the SHA-256 digest of each value, with a unique index. Each request reads
  the store once to resolve its value, and once more to delete a session found idle. No result
  is cached, so the next request of a
  disabled account is refused. The value of an API token is returned once, in the answer of its
  creation.
- **Passwords are hashed with scrypt** from the Python standard library
  (`hashlib.scrypt`): N = 2^15, r = 8, p = 3, a random 16-byte salt and a 32-byte derived key,
  with `maxmem` set to 64 MiB. The stored text names the algorithm and its parameters, so the
  parameters can be raised later and an old hash still verifies. At most two password checks or
  hashes of a new password run at the same time in one `sync-api` process; a request that waits
  more than 5 seconds for its turn gets `503 sign-in-busy`. With the default parameters, two
  computations use about 64 MiB. A stored hash is verified only when its parameters need at
  most 64 MiB, so password hashing uses at most about 128 MiB, whatever the number of requests. A password has at most 1,024 characters,
  so the size of a request does not set the cost of a check.
- **Repeated failed sign-ins refuse the name for a period.** After 5 failed sign-ins for one name
  within 15 minutes, a sign-in for that name is refused for 15 minutes before the password is
  checked, and the account is not disabled. A wrong current password in a password change counts
  as a failure. An attempt made during the refusal does not count and does not extend it. A name
  that has no account is counted in the same way and runs one password check against a fixed
  hash, so the answer does not show whether the account exists. An administrator ends the refusal
  for any account, `admin` included; a restart of `sync-api` also ends it for `admin`. Requests
  with a token are not affected. The table holds at most 10,000 rows; to make room, it deletes
  rows whose window has passed first and never deletes a refusal in force, and when only
  refusals in force remain, a new name is not recorded.
    - Each `sync-api` process runs one password check for a name at a time, and reads the
      refusal again immediately before the check. A request that waits more than 5 seconds for
      the check of the same name gets `503 sign-in-busy`. The lock is held in the memory of the
      process, so with P processes at most 5 + (P − 1) passwords are checked for each refusal.
- **No cookie.** The service sets no cookie. The CLI keeps its session token in `sessions.json`
  in its application directory, with mode `0600`. The web interface asks for an account name and
  a password, and keeps the session token that the sign-in returns in `sessionStorage`, under the
  key `infrahub-sync.session-token`, for the browser tab only
  ([ADR 0043](0043-the-web-interface-is-served-at-the-root-and-the-api-under-api.md),
  `dev/specs/017-serve-web-interface/`). It has no field for an API token.
- **Disabling an account deletes its tokens and its sessions**, so enabling it restores none of
  them. The store writes a new session or a new API token only while the account is active and,
  for a sign-in, still has the password that was checked: it locks the account row in the
  transaction of the insert. A disable or a deletion that runs at the same time either comes
  first, and the insert is refused, or comes after, and deletes what was inserted. A password
  change does the same for a new session; it does not delete API tokens.
- **Each accepted account change and its audit event are written in one transaction**, as
  [ADR 0033](0033-an-event-is-saved-in-the-transaction-of-its-decision.md) requires for the
  events of runs. A failure of either writes neither. A `PATCH /accounts/{name}` that changes
  both the state and the level writes each change in its own transaction, so a failure of the
  second keeps the first and its event. A refused account action writes its
  refusal event (`infrahub_sync.account.refused`) on its own.
- **`INFRAHUB_SYNC_SERVICE_BEARER_TOKENS` is removed in the same release, with no transition
  period.** The service no longer reads it. This rests on the assumption that V3 has no
  production deployment (`spec.md`, Assumptions).

## Consequences

- A team adds a person, replaces a lost password or disables an account with one command, with
  no edit to a deployment file and no restart.
- The only sign-in secrets in a deployment file are the password and the optional token of
  `admin`. An operator who can edit the environment of `sync-api` can always recover
  administrator access.
- Scripts keep presenting a token in `INFRAHUB_SYNC_API_TOKEN`; only its value changes.
- Every request opens one more connection to the product store, because the store has no
  connection pool.
- A person who knows an account name can keep that account from signing in with its password,
  by failing 5 times in each 15-minute window. Requests with the account's API tokens still
  work, and an administrator can end the refusal.
- A deployment that set only the removed variable has no working token after the upgrade until
  it sets the `admin` variables.
- Sync displays an API token value once, to the account that created it. Principle VI of the
  constitution is amended to allow this.

## Alternatives considered

- **A session cookie for the web interface.** Rejected: it reverses the decision of spec 017 that
  the service sets no cookie, and it would need protection against cross-site request forgery.
- **Signed tokens that the API verifies without reading the store (for example JWT).**
  Rejected: the next request of a disabled or deleted account must be refused, which needs a
  read of the store.
- **argon2 (`argon2-cffi`).** Rejected for now: a new compiled dependency in the `service` extra.
  The stored hash names its algorithm, so a later change is possible.
- **The strongest scrypt setting of the OWASP Password Storage Cheat Sheet, N = 2^17.**
  Rejected: one check needs 128 MiB, and `docker-compose.yml` sets no memory limit for
  `sync-api`.
- **A limit for each client address.** Rejected: the Compose deployment is behind a proxy or
  bound to the loopback address, so the API often sees the same address for every person.
- **An "initial" password, applied once (`INFRAHUB_SYNC_INITIAL_ADMIN_*`).** Rejected: the
  `admin` account must follow the environment at every start, so that an operator can rotate the
  password and recover access by a restart.

## Amendment, 2026-12-07: an Account Manager manages accounts

[ADR 0066](0066-built-in-roles-grant-the-operations-of-an-account.md) adds four built-in roles, which give management operations to an account that is not an
administrator. The body above is unchanged and records the decision as it was taken.

- An Account Manager creates ordinary accounts. Disabling, enabling, deleting, unlocking, setting the
  password, and listing or deleting the API tokens of an account are open to an Account Manager only
  for an account that is not an administrator, is not their own, and holds nothing that the Account
  Manager lacks. Role changes follow the next rule instead.
- An Account Manager grants or revokes a role at once only when they hold that role and the account
  changed is not their own, whatever other roles that account holds. Any other grant or revoke,
  including a change to their own roles, becomes a request that an administrator other than the
  requester and the account changed decides. When an Account Manager set the account's password, a
  grant waits for a handoff by an administrator if the account would then hold a role that the
  manager who set its password, or any manager who set it earlier, lacks.
- Setting the administrator level, deciding a role request and completing a sign-in handoff still
  need an administrator.
- Every account except `worker` views and runs syncs without a role.
