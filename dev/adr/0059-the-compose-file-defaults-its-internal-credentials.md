# 59. The Compose file defaults its internal credentials

**Status**: Accepted; amended 2026-12-16
**Date**: 2026-11-26, amended 2026-12-16 (see [Amendment, 2026-12-16](#amendment-2026-12-16-the-account-and-encryption-values-get-public-defaults))
**Source**: maintainer decision; partly supersedes the credentials rule of
[ADR 0016](0016-the-compose-deployment-is-one-tag-pinned-file.md)

## Context

[ADR 0016](0016-the-compose-deployment-is-one-tag-pinned-file.md) made every credential of the
root `docker-compose.yml` required with `${VAR:?…}`. It rejected default passwords under
Principle VI of the constitution, which said credentials are never committed.

As a result, someone who wants to try Sync had to write nine credentials into `.env` before
Compose would start a container. Six of them are used only between the file's own services, on
the deployment's network: the PostgreSQL administrator, product and Prefect passwords, the object
store keys, and the Prefect API credential. None of the services that use them publishes a port.

The other three are different:

- `INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD` signs in the `admin` account on the published Sync API
  port.
- `INFRAHUB_SYNC_WORKER_TOKEN` is the token of the `worker` account, which the published port
  accepts and which reads the values of stored credentials.
- `INFRAHUB_SYNC_ENCRYPTION_KEY` encrypts the stored credentials of sources and destinations.

At this stage of V3, the maintainers want people to be able to test Sync with as few steps as
possible. An operator who runs a deployment with real data can set every value in `.env`.

## Decision

- The six internal credentials get fixed, non-empty defaults in `docker-compose.yml` with
  `${VAR:-default}`, the same value at every reference:
    - `INFRAHUB_SYNC_POSTGRES_ADMIN_PASSWORD`: `infrahub-sync-postgres-admin`
    - `INFRAHUB_SYNC_PRODUCT_PASSWORD`: `infrahub-sync-product`
    - `INFRAHUB_SYNC_PREFECT_PASSWORD`: `infrahub-sync-prefect`
    - `INFRAHUB_SYNC_PREFECT_AUTH_STRING`: `infrahub-sync-prefect-api`
    - `INFRAHUB_SYNC_S3_ACCESS_KEY`: `infrahub-sync`
    - `INFRAHUB_SYNC_S3_SECRET_KEY`: `infrahub-sync-object-store`
- `INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD`, `INFRAHUB_SYNC_WORKER_TOKEN` and
  `INFRAHUB_SYNC_ENCRYPTION_KEY` stay required, for the reasons in the context.
- The credentials of sources and destinations are not in `.env`: an administrator stores them in
  the Sync API, which encrypts them with `INFRAHUB_SYNC_ENCRYPTION_KEY`.
- The constitution (version 1.5.0) allows this as a named exception to Principle VI.
- The file's header comment and the operator documentation state each default and say to replace
  it for a deployment that holds real data.

## Consequences

- A test deployment starts with three variables set instead of nine.
- The six defaults are public, because they are written in the file. A deployment that keeps them
  depends on its Docker network alone to keep other processes away from PostgreSQL, the object
  store and the Prefect API. Anyone who can reach that network with the Prefect default can
  change what the worker runs.
- An operator who forgets to set a value gets the default without a warning, where Compose
  stopped before.
- PostgreSQL sets a role's password only when it creates the role. A deployment that first starts
  with the defaults keeps them in the database until an operator changes them there as well as in
  `.env`.
- The contract tests now check that every reference to an internal credential carries the same
  default, and that an empty Prefect credential falls back to that default rather than starting an
  unauthenticated server.

## Alternatives considered

- **Keep every credential required (ADR 0016).** Rejected for now: it keeps the safest default,
  but every first run needs a generated `.env`, which the maintainers consider too much for
  people who are trying Sync.
- **Default every credential, the `admin` password, the worker token and the encryption key
  included.** Rejected: the API port is published on the host, so a known default password or
  token would let any local process, or any host when `INFRAHUB_SYNC_BIND_ADDRESS` is changed,
  act as an administrator or read the stored credentials. A known encryption key would make the
  encryption of stored credentials useless.
- **Keep the root file unchanged and ship the defaults in a separate test file or override.**
  Rejected: ADR 0016 keeps the deployment to one file, and a root `docker-compose.override.yml`
  would be merged into the operator file without notice.

## Amendment, 2026-12-16: the account and encryption values get public defaults

The product owner decided that a Compose deployment starts with no `.env`, as Infrahub's own
Compose file does. The three values that this record kept required, and the API token of `admin`,
get fixed, public defaults in `docker-compose.yml`, written with `${VAR:-default}` at every reference:

- `INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD`: `infrahub-sync-admin`
- `INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN`: `infrahub-sync-admin-token`, and the same value for
  `INFRAHUB_SYNC_API_TOKEN`, which the `cli` service presents
- `INFRAHUB_SYNC_ENCRYPTION_KEY`: `aW5mcmFodWItc3luYy1wdWJsaWMtZGVmYXVsdC1rZXk=`, the base64 text of the
  32 bytes `infrahub-sync-public-default-key`
- `INFRAHUB_SYNC_WORKER_TOKEN`: `infrahub-sync-worker-token`

Each default passes the checks of `infrahub_sync/service/settings.py`, and the default worker token
differs from the default `admin` token, as those checks require. The Sync API itself still refuses to
start without the password, the key and the worker token, and the Helm chart still has no default for
any of them: only the Compose file supplies one. The constitution is amended to version 4.2.0 to allow
these defaults.

This reverses the second alternative considered above. The risk that it names stays: the published
port accepts the default `admin` password, `admin` token and worker token, and anyone who knows the default key can
read a copy of the stored credentials. The port binds to `127.0.0.1` by default, which limits the
risk to processes on the host until an operator changes `INFRAHUB_SYNC_BIND_ADDRESS`.

Consequences:

- A trial deployment starts with `docker compose up -d --wait` and no settings.
- The defaults are public and the same in every deployment, so an operator must replace them before
  the deployment holds real data. The installation page warns of this and links to the page that
  sets them. The encryption key must be replaced before the first credential is stored, because the
  Sync API refuses to read a credential stored with another key, and an administrator then enters
  each credential again.
- The `cli` service of the file authenticates as `admin` with no `.env`. An operator who replaces the
  `admin` token sets the same value in `INFRAHUB_SYNC_API_TOKEN`.
- Compose no longer stops on a missing value. An operator who forgets one gets the public default
  without a warning.
- The contract tests now check that every reference to each of these values carries the same
  default, and that the values Compose resolves with no settings pass the checks of the Sync API and
  of the worker.

The body above is unchanged; where it says these three values stay required, this amendment takes
precedence.
