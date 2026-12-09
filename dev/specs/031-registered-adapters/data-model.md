# Data Model: Maintained adapters are registered, not built into Sync

Revised on 2026-11-30 for one active version of each adapter, the history, the kept files, the builds in the
worker, the adapter sources and the package index setting ([spec.md](./spec.md), the two sessions of
2026-11-30). Revised on 2026-12-02 (second session): the package index setting is removed, and the worker reads the
build network from its environment.

Revised on 2026-12-07 for the Git-only model ([spec.md](./spec.md), sessions of 2026-12-05 and 2026-12-07;
[requirements-map-2026-12-07.md](./requirements-map-2026-12-07.md); records 0067 to 0070). An administrator,
bootstrap or the migration installs an adapter version from an adapter source. The Sync API fetches the source from
Git during the install request and stores it in PostgreSQL. Each sync worker, and the Sync API for the Infrahub
adapter, installs the locked wheels itself. There is no build job, no adapter file, no kept file and no activation.
Where the sources do not decide a table, a column or a value, this file says that it is not known.

## The rule on tables

No column is added to a table that a release or `feature/v3-develop` already holds ([research.md](./research.md),
R6). The tables that this branch created are in no release, and MAY change before the first release (spec.md,
session 2026-11-30, second). `stored_credentials` and the other tables of the base branch stay untouched. Each
table is created with `CREATE TABLE IF NOT EXISTS`, as the tables of spec 027 are.

A development database of this branch that holds an earlier shape of a table of this branch is not upgraded in
place: the product store refuses it, and the developer starts with an empty database.

*Changed on 2026-12-07 (record 0067, migration plan; [handoff-2026-12-05.md](./handoff-2026-12-05.md),
"Migration"):* the tables `adapter_versions`, `adapter_history` and `run_adapter_uses` are not on
`feature/v3-develop`, so they are redefined. A development stack of this branch needs empty volumes, and its S3
objects under `adapters/` and `adapter-sources/` go with them. The column `adapter_history.reserved_name_override`
(decision of 2026-12-01) goes with the reserved names.

## Summary

| Table | State |
| --- | --- |
| `adapter_versions` | Created on this branch. Redefined on 2026-12-07: no file columns; the commit, the tag or commit of the request, the directory, the address and the lock SHA-256 are recorded. |
| `adapter_version_sources` | New on 2026-12-07: the stored source. One row for each adapter version (T227). |
| `configuration_version_adapters` | Created on this branch. Unchanged in shape; an install by an account, by bootstrap or by the migration inserts rows too. |
| `run_adapter_uses` | Created on this branch. Redefined on 2026-12-07: it records the commit SHA and the lock SHA-256, for the Infrahub adapter too. |
| `adapter_active_versions` | Which version of each adapter is active. No activation writes it after 2026-12-07. |
| `adapter_history` | Each install by an account, by bootstrap and by the migration. Redefined on 2026-12-07. |
| `adapter_history_findings` | The configurations that were not valid with the version of one history entry. Unchanged. |
| `adapter_worker_readiness` | New on 2026-12-07. The versions that each worker has ready and its last pre-heat error (T251). |
| `adapter_sources` | Each adapter source: a name, an HTTPS address and an optional encrypted token. |
| `adapter_build_jobs` | Removed on 2026-12-07 (FR-099, record 0067). |
| `build_release_claims` | Removed on 2026-12-07 (FR-099, record 0067). |
| `adapter_package_index` | Removed on 2026-12-02 (second session). It held the main index of the package index setting. |
| `adapter_package_index_extras` | Removed on 2026-12-02 (second session). It held the additional indexes of the package index setting. |

Changed on 2026-12-02 (second session of [spec.md](./spec.md)): the package index setting leaves the Sync API, so
its two tables are removed. They were created on this branch, so the rule on tables allows it.

## `adapter_versions`

One row for each adapter version that Sync has known. The row is never deleted (R7), also after the expiry task
removes its stored source (FR-096).

*Changed on 2026-12-07 (FR-013, FR-014, FR-091, record 0067):* the columns of the adapter file go. The row records
what an install from an adapter source fetched.

| Column | Type | Rule |
| --- | --- | --- |
| `adapter_name` | text | Part of the key. Matches the name in the declaration. |
| `adapter_version` | text | Part of the key. A version as the declaration states it, normalized. |
| `sha256` | text | 64 hexadecimal characters. The SHA-256 of the stored source (FR-013, FR-091). Never changes for a key (FR-014). *Changed on 2026-12-07: it was the SHA-256 of the adapter file.* |
| `declaration` | JSON text | The declaration as read from `infrahub-sync-adapter.json` in the adapter directory (FR-007). |
| `sync_versions` | text | Copied from the declaration, so that a start can check it without parsing. |
| `libraries` | JSON text | Each carried library with its version, and each requirement of the adapter and of the carried libraries. Read from the lock at the install, so that the library checks run again without the source (FR-015, FR-027). *Changed on 2026-12-07: read from the file.* |
| `origin` | text | Who installed the version: an account, bootstrap or the migration (FR-016). The value `image` goes (FR-099). *Recorded on 2026-12-07 (T227):* the check still accepts `api` only; the values of bootstrap and the migration come with the task that adds them. |
| `state` | text | `registered` or `removed`. Whether the column stays, and what it describes after 2026-12-07, is not known (see "Removal of a version"). *Recorded on 2026-12-07 (T261, chunk 10):* `removed` means that the expiry task removed the stored source. *Changed on 2026-12-08:* or that an administrator removed it. |
| `registered_by` | text | Account identifier, or the actor of bootstrap and the migration, shown as `start` (FR-016, FR-057). Whether the stored value stays `sync:bootstrap` is not known. |
| `registered_at` | timestamp | The time the version was installed. |
| `removed_by` | text, null | Whether the column stays is not known (see "Removal of a version"). *Recorded on 2026-12-07 (T261, chunk 10):* `sync:expiry` for a row that the expiry task changes; an earlier database can hold an account. *Changed on 2026-12-08 by the product owner:* the account identifier for a removal by an administrator. |
| `removed_at` | timestamp, null | Whether the column stays is not known. *Recorded on 2026-12-07 (T261, chunk 10):* the time of the install whose transaction removed the stored source. *Changed on 2026-12-08:* or the time of a removal by an administrator. |

New facts that the row records (FR-013). *Decided on 2026-12-07 (T227) by the implementer, not confirmed by the
product owner:* the column names reuse those of the removed build jobs.

| Column | Type | Rule |
| --- | --- | --- |
| `adapter_source_name` | text | The name of the adapter source, a copy. |
| `adapter_source_address` | text | The address of the adapter source, a copy. |
| `git_reference` | text | The tag or commit that the request named. |
| `directory` | text | The directory of the repository. |
| `git_commit` | text | The commit SHA that the Sync API fetched: 40 or 64 hexadecimal characters. |
| `lock_sha256` | text | The SHA-256 of `uv.lock`, 64 hexadecimal characters. |

Each is `NOT NULL`. In the JSON of an adapter version, they are `adapter_source`, `address`, `reference`,
`directory`, `commit` and `lock_sha256`: the keys that the `source` of a history entry already has (T227). The
resource gives them from T237.

Removed on 2026-12-07 (decision 2 of 2026-12-05, FR-099, handoff "Migration"):

- `size_bytes`, `python_tag` and `platform`: there is no adapter file, and the worker installs the wheels of its
  own processor type (FR-065).
- The value `image` of `origin`: the Sync image carries no adapter (FR-004, decision 9 of 2026-12-05).

Rules:

- Primary key `(adapter_name, adapter_version)`.
- A name and version keeps one `sha256`. An install of the same name and version with the same `sha256` makes it
  the active version again, and stores its source again when the source was removed. An install with another
  `sha256` is refused with `409 adapter-version-exists` (FR-014). *Changed on 2026-12-07: an install of the same
  file stored no object and did not change the active version.*
- Every row has a commit SHA and a repository address (FR-061).
- Rows of `infrahub` and `genericrestapi` exist as for any other adapter (FR-022b). *Changed on 2026-12-07: no row
  had these names, because both adapters were part of the Sync package (FR-002, FR-076).*
- The declaration of the Infrahub adapter states the role `destination`, and every other declaration the role
  `source` only (FR-011). How Sync recognises the Infrahub adapter, by its name or by its address and directory, is
  not known.
- *Removed on 2026-12-07 (FR-020):* the rule that a row with a name of the image list has the origin `image` or comes
  from the OpsMill repository at a release tag. The reserved names are removed.

### Removal of a version

*Changed on 2026-12-07 (FR-042, FR-043, FR-058, FR-096):* no version is kept for an activation, and the rule of five
kept files is removed. The expiry task (`sync:expiry`) removes the stored source of a version when the version is
not active and no unfinished run uses it. The version row stays.

Not known:

- whether `adapters remove` and `DELETE /api/adapters/{name}/versions/{version}` stay, and with them a removal by an
  administrator and its refusal for the active version (FR-042, FR-043, FR-048);
- whether `state`, `removed_by` and `removed_at` then describe the stored source, a removal by an administrator, or
  nothing.

*Decided on 2026-12-07 (T261) by the advisor, not confirmed by the product owner:* `adapters remove` and
`DELETE /api/adapters/{name}/versions/{version}` are removed. *Recorded on 2026-12-07 (chunk 10):* the decision did
not cover the three columns, so the narrowest reading was taken: the columns stay and describe the stored source.
The expiry task deletes the row of `adapter_version_sources` and sets `state = removed`, `removed_by = sync:expiry`
and `removed_at` in the same transaction; an install of the same checksum sets them back (FR-014). The store method
of a removal by an administrator, its refusal of the active version (`AdapterVersionActiveError`) and the event
`adapter.removal_refused` are removed. *Decided on 2026-12-07 (T262):* the expiry task runs in the transaction of
each install that makes a version active, as before 2026-12-07, and writes `adapter.removed` by `sync:expiry`; the
rule of what it keeps is in `contracts/http-api.md`, "Removal of a stored source by the expiry task".

*Changed on 2026-12-08 by the product owner:* `adapters remove` and `DELETE /api/adapters/{name}/versions/{version}`
stay, with the store method `remove_adapter_version`, its refusal of the active version (`AdapterVersionActiveError`,
`409 adapter-version-active`) and `adapter.removal_refused`. A removal by an administrator writes what the expiry task
writes, in one transaction: it deletes the row of `adapter_version_sources` and sets `state = removed`, `removed_by`
(the account identifier) and `removed_at`. `adapter.removed` names the account, and the reason when one is given
(optional since 2026-12-08). An unfinished run does
not keep the version from this removal; the version row, the history rows and `run_adapter_uses` stay. The three
columns keep their meaning: `state` says whether the stored source is present, and `removed_by` is `sync:expiry` or
an account.

## The stored source

New on 2026-12-07 (FR-091, record 0067). One row for each adapter version: the source that the Sync API fetched
from Git during the install request. *Decided on 2026-12-07 (T227) by the implementer, not confirmed by the product
owner:* the table is `adapter_version_sources`.

| Column | Type | Rule |
| --- | --- | --- |
| `adapter_name` | text | With `adapter_version`, the primary key, and a reference to `adapter_versions`. |
| `adapter_version` | text | |
| `sha256` | text | The SHA-256 of the bytes of the source; equal to `adapter_versions.sha256`. |
| `size_bytes` | integer | The size of the bytes of the source, before the base64 encoding. |
| `content` | text | The bytes of the source, base64 text: the store has no binary column. |
| `stored_at` | timestamp | |

The bytes depend only on the paths and the contents of the files: the files are sorted by path, and each path and
each content is written after its length, with no compression and no time
(`infrahub_sync/product_store/adapter_sources_stored.py`, format 1). The same commit therefore always gives the same
checksum (FR-014).

The row holds:

- the adapter directory;
- the root `pyproject.toml` and `uv.lock` of the workspace;
- the workspace members that the adapter uses (FR-005, FR-067).

Rules:

- Written in the same transaction as the version row and the history entry (FR-062, FR-091).
- Holds no wheel (FR-091).
- Its SHA-256 is `adapter_versions.sha256` (FR-013, FR-091). A worker checks the stored source against it before it
  installs the version (FR-030c).
- A size limit refuses an install whose source is too large, before anything is stored (FR-015, FR-091). *Decided
  on 2026-12-07 (T225), not confirmed by the product owner:* the limit is `INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES`,
  16 MiB by default, with the cause code `adapter-source-too-large`, as for the source archive of the alpha.
- *Decided on 2026-12-07 (T226), not confirmed by the product owner:* a deployment with a SQLite product store keeps
  the stored source in the same table.
- Removed by the expiry task when the version is not active and no unfinished run uses it (FR-096). A run of verify,
  apply or resume uses the Infrahub adapter version that its plan recorded, so its source stays while the run is
  unfinished (FR-093, record 0069).
- Stored again by an install of the same name, version and checksum (FR-014).
- Holds no token.

## `adapter_active_versions`

One row for each adapter that has an installed version.

| Column | Type | Rule |
| --- | --- | --- |
| `adapter_name` | text | Primary key. |
| `adapter_version` | text | With `adapter_name`, references `adapter_versions`. |
| `history_id` | text | The entry of `adapter_history` that made this version active. |
| `updated_at` | timestamp | |

Rules:

- The active version is the version installed most recently, even when its number is lower (FR-051, record 0068).
- Inserted by the first install of the adapter, by an account, by bootstrap or by the migration. Never deleted.
- Changed by each install, in the transaction that writes the history entry, the stored source, the validation
  rows, the warning and the audit event. *Changed on 2026-12-07 (FR-051, FR-056, record 0068): an activation and a
  start that installed the version of the image changed it too; both are removed.*
- The install transaction sends a PostgreSQL notification (`NOTIFY`), so each sync worker pre-heats the new version
  (FR-094, record 0070). *Decided on 2026-12-07 (T250), not confirmed by the product owner:* the channel is
  `infrahub_sync_adapters`, and the notification carries the adapter name only. The worker trusts nothing in it: it
  reads every active version from this table when a notification arrives. Only the PostgreSQL product store sends
  it (`SELECT pg_notify(...)`, in the install transaction, so it is delivered when the transaction commits).
- Every transaction that changes the row, or that reads it to validate a configuration version (registration,
  schedule change, install), locks it first. *Changed on 2026-12-07: the activation and the removal of a kept
  version no longer take the lock (FR-042, FR-056).*
- A run reads the row at its start (R10), once for each process. Verify, apply and resume do not read it for the
  Infrahub adapter: they use the version that the plan recorded (FR-093).
- A sync worker reads every row at its start and after each reconnection of its listening connection. With a SQLite
  product store, it reads them at its start only (FR-094).

## `adapter_history`

One row for each install by an account, by bootstrap and by the migration (FR-057). Never changed and never
deleted, also after the stored source of its version is removed (FR-044, FR-057).

*Changed on 2026-12-07 (FR-057, record 0068):* the `activate` action, the `archive`, `file` and `image` source kinds,
`build_job_id` and `reserved_name_override` go.

| Column | Type | Rule |
| --- | --- | --- |
| `history_id` | text | Primary key. |
| `adapter_name` | text | |
| `adapter_version` | text | The version that the install made active. |
| `sha256` | text | The SHA-256 of the stored source. A copy, so that it stays readable after the source is removed. |
| `action` | text | `install`. Whether `start` stays a value for bootstrap and the migration, next to the actor `start`, is not known. `activate` is removed (FR-056); the check of a new table accepts `install` and `start` only (T215). *Recorded on 2026-12-07 (T227):* `start` stays, unchanged, until the task of bootstrap and the migration. |
| `previous_version` | text, null | The version that was active before, or null for the first. |
| `actor` | text | Account identifier, or the actor of bootstrap and the migration, shown as `start` (FR-057). Whether the stored value stays `sync:bootstrap` is not known. |
| `reason` | text, null | The reason of the administrator (FR-021), or null when the request gave none. For bootstrap and the migration, a fixed text that names the cause. The text is not known. *Changed on 2026-12-08 by the product owner: the reason is optional. The column accepts `NULL` with no migration; a database created by an earlier build of this branch must be created again, or altered with `ALTER TABLE adapter_history ALTER COLUMN reason DROP NOT NULL`.* |
| `source_kind` | text | *Recorded on 2026-12-07 (T227):* the column stays, with `adapter-source` as its only value. `archive` (FR-060), `file` (FR-063) and `image` (FR-099) are removed. |
| `source` | JSON text | The name and the address of the adapter source, the tag or commit of the request, the directory and the commit SHA. Copies, so that they stay readable after the adapter source is deleted. Never a token. Whether these facts stay in this JSON text or become columns is not known. |
| `invalid_configurations` | integer | The number of configurations that the warning listed (FR-053). |
| `recorded_at` | timestamp | |

Removed on 2026-12-07:

- `build_job_id`: there is no build job (FR-099, decision 1 of 2026-12-05).
- `reserved_name_override`: the reserved names and `--allow-reserved-name` are removed (FR-020, FR-099).

Rules:

- Written in the transaction that changes `adapter_active_versions` and writes the stored source (FR-062).
- An install with `--check` writes no row (FR-055). *Decided on 2026-12-07 (T231), not confirmed by the product
  owner:* `--check` stays; it fetches the source, runs every check of FR-015 and stores nothing.
- Each entry gives the actor, the version, the time, the reason, the adapter source and its address, the tag or
  commit that the request named, the directory, the commit SHA and the checksum (FR-057). The SHA-256 of the lock
  is recorded on the version (FR-013); whether the entry copies it is not known.

## `adapter_history_findings`

The warning of one history entry: each configuration version that was not valid with the version that the entry
made active. Unchanged in shape.

| Column | Type | Rule |
| --- | --- | --- |
| `history_id` | text | References `adapter_history`. |
| `config_id` | text | References `configurations`. |
| `registry_version` | integer | |
| `latest` | boolean | Whether this was the latest version of the configuration at that time. |
| `findings` | JSON text | Each finding with its `severity`, its `code` and its `location`. No message, as in the failure record of a run (R12). |

Rules:

- Primary key `(history_id, config_id, registry_version)`. Written with the history entry. Never changed.
- The answer of an install, the adapter page and the health check read the warning from here. The health check
  counts the configurations of the entry that made each active version active and that have no later validation
  with it (FR-034). *Changed on 2026-12-07: the answer of an activation and the build job read it too; both are
  removed (FR-056, FR-099).*

## `adapter_worker_readiness`

New on 2026-12-07 (FR-095, record 0070). Each worker records the versions that it has ready and its last pre-heat
error. *Decided on 2026-12-07 (T251), not confirmed by the product owner:* the table and its rules below.

| Column | Type | Meaning |
|---|---|---|
| `host_name` | text | The host name of the worker process (the container name in Compose). Part of the key. |
| `started_at` | text (UTC time) | When the pre-heat of the worker process started. Part of the key, so a restarted worker has a new row. |
| `role` | text | `sync-worker` or `sync-api`. Only `sync-worker` rows are counted. |
| `ready_versions` | text (JSON) | A list of `{"name", "version", "sha256"}`: each active version whose installed directory and manifest exist on the worker. |
| `last_error_code` | text, nullable | The cause code, or the class name of the error, of the last pre-heat pass that failed. Never the text of an error. |
| `last_error_adapter` | text, nullable | The adapter of that error. |
| `last_error_version` | text, nullable | The version of that error. |
| `last_error_at` | text (UTC time), nullable | When that error was recorded. |
| `refreshed_at` | text (UTC time) | When the worker last wrote the row. |

Rules:

- The pre-heat thread of the worker writes its row after each pre-heat pass and every 60 seconds. The alive-file
  loop never writes it, because the alive-file loop calls no other service.
- Each write removes the rows whose `refreshed_at` is older than 180 seconds. Every read ignores those rows too, so
  a row stays out of the counts when every worker stopped and no write removed it.
- A pre-heat pass that ends with no error clears the last error.
- The health page and `adapters show` give, for each version, the number of `sync-worker` rows that have it ready
  (FR-016, FR-034a, FR-095). `GET /api/health` also gives the last pre-heat error of each worker (FR-034a).
- The Sync API writes a row of its own, with the role `sync-api`, from the step that makes it install and pre-heat
  the Infrahub adapter (T281). Until then no `sync-api` row is written.
- A pre-heat that fails does not stop the worker (FR-094).

## The installed directory and its manifest

New on 2026-12-07 (FR-030a, FR-030c, record 0070). This is a file on each sync worker and in the Sync API, not a
table.

- The worker builds the directory of a version in a scratch location from the stored source, checked against its
  SHA-256, and from the wheels, each checked by `uv --require-hashes` against the lock.
- It computes the digest of the directory, writes it to a manifest next to the directory, and publishes both by
  atomic rename.
- Each run computes the digest again and compares it with the manifest before the import (FR-027).
- The installed directories and the `uv` cache are on one disk volume that allows the execution of compiled
  libraries (FR-030a). The setting of that directory keeps the name `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` (T228).
- The pre-heat removes only versions that are no longer active and that no running stage leases (FR-030c).
- *Decided on 2026-12-07 (T258), not confirmed by the product owner; recorded on 2026-12-07 (chunk 9):*
    - `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES` stays as the limit on the unpacked size of one version, which the
      check of an installed directory reads. No version is removed to keep the volume within it: an install removes
      no other directory.
    - The pre-heat removes the inactive versions after each pass and every 60 seconds, with what a stopped install
      left. The lock files `<sha256>.use` and `<sha256>.make` stay, so a process that waits on one holds the same
      file as the next process that opens it.
    - The `uv` cache is not pruned. `uv cache prune` removes only cache entries that `uv` itself no longer
      references, and keeps a wheel that no installed directory uses.
- *Decided on 2026-12-07 (T230), not confirmed by the product owner:* a directory that differs from its manifest is
  installed again only when no other stage leases it; otherwise the run is refused with `adapter-checksum-mismatch`.
- *Decided on 2026-12-07 (T231), not confirmed by the product owner:* the checks of the content of a file (no `.pth`
  file, no entry point of the adapter group) apply to the installed directory (FR-015).
- *Decided on 2026-12-07 (T229), not confirmed by the product owner:* a directory is named
  `<name>/<version>/<sha256 of the stored source>`. The manifest is JSON with a format number and the digest of
  `directory_digest` (`infrahub_sync/adapter_files/git_runtime.py`), for example `{"format": 1, "digest": "…"}`. T241
  implements it.
- *Recorded on 2026-12-07 (chunk 6, T241):* the directory is
  `<INFRAHUB_SYNC_ADAPTER_UNPACK_DIR or the scratch directory of the stage>/installed/<name>/<version>/<sha256>`, and
  its manifest is `<sha256>.manifest.json` next to it (`infrahub_sync/adapter_files/manifest.py`). The size of each
  directory is kept in `<sha256>.bytes` for the bound on the directories. A worker reads the stored source only when
  it installs the version, and checks its SHA-256 against the version row first.

## `adapter_sources`

One row for each adapter source (FR-072).

| Column | Type | Rule |
| --- | --- | --- |
| `name` | text | Primary key. The pattern of stored credential names. |
| `address` | text | An HTTPS address with no user, no password, no query and no fragment. |
| `token_key_id` | text, null | The identifier of the key that encrypted the token (chunk 9 of Phase 11). |
| `token_nonce` | text, null | The nonce of the encryption, base64 text. |
| `token_ciphertext` | text, null | The access token, encrypted with the key that encrypts stored credentials (FR-072a), base64 text. Null for a public repository. |
| `created_by` | text | Account identifier, or the actor of bootstrap for the row of `opsmill/infrahub-sync-adapters` (FR-031). The stored value of that actor is not known. |
| `created_at` | timestamp | |
| `updated_by` | text, null | The account that last changed the token. |
| `updated_at` | timestamp, null | |

Rules:

- `address` never changes: the Sync API uses a token only for the address stored with it (FR-069). To change the
  address, an administrator deletes the adapter source and creates another.
- The token never leaves the Sync API. The Sync API uses it only in the `git` processes that fetch from that
  address during an install (FR-069). *Changed on 2026-12-07: the Sync API released it to the worker of a build job,
  through a route that is removed (FR-099).*
- On a new deployment, bootstrap creates the row of `https://github.com/opsmill/infrahub-sync-adapters` (FR-031).
  The name that bootstrap gives it is not known.
- A deletion removes the row. History entries and version rows keep their copy of the name and the address.
  *Changed on 2026-12-07 (FR-072):* the refusal while a build job of the adapter source is `waiting` or `building`
  goes with the build jobs. Whether a deletion is refused while an active version or the list of maintained adapters
  names the adapter source is not known. The index `adapter_build_jobs_source` and the lock that the creation of a
  build job took go with the build jobs.
- No read route, CLI output or record holds the token; a listing says whether one is set.
- The ciphertext is bound to the name and the address of its row: the associated data of the cipher names them
  (chunk 9 of Phase 11).

## `adapter_package_index` and `adapter_package_index_extras` (removed)

Removed on 2026-12-02 (second session of [spec.md](./spec.md), FR-068, FR-072a). The two tables held the main index
and the additional indexes of the package index setting, with their user names and passwords encrypted with the
key of stored credentials. The product store no longer creates them, and the code that read them goes:

- A development database of this branch keeps the two tables until the developer starts with an empty database;
  the store does not read them and does not drop them.
- No release and no `feature/v3-develop` holds them, so no deployment migrates a value.

## What the sync workers and the Sync API read from their environment

*Changed on 2026-12-07 (FR-068, FR-073, FR-073a, record 0067):* the build worker is removed. Each sync worker and the
Sync API read the same package index settings, so that both use one set of deployment values. Sync stores none of
these values: the deployment sets them, and each service reads them when it starts.

| Value | Where the service reads it | Where it goes |
| --- | --- | --- |
| The main index | `INFRAHUB_SYNC_RUNTIME_INDEX_URL`. Empty, its default, means the public index (PyPI) (T228). | Each `uv` process that installs a version |
| The additional indexes | `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS` (T228) | Each `uv` process that installs a version |
| The user name and the password of an index | An optional netrc secret mounted on `sync-worker` and on the Sync API, named by `INFRAHUB_SYNC_RUNTIME_NETRC_FILE` (T228). | The environment of the one `uv` process that reads that index |
| The proxy | `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY` and their lower-case forms | The environment of each `uv` process, and of each `git` process of the Sync API, unchanged |
| The certificates | The files of `INFRAHUB_SYNC_CA_CERTIFICATES`, mounted at `INFRAHUB_SYNC_CA_DIRECTORY` | One bundle, given to `uv` as `SSL_CERT_FILE` and to `git` as `GIT_SSL_CAINFO` |

Rules:

- The documented default is a public index, or a mirror or a proxy that authenticates by network (FR-068).
- Any installed adapter can read the netrc file, as it can already read the worker token and the database address;
  the documentation states it (FR-068).
- The token of an adapter source is in the environment of the `git` processes of the Sync API that read that adapter
  source only (FR-073).
- No log line, event, failure record or history entry holds a user name, a password, a token or a proxy value. The
  output of `uv` and `git` is redacted of them before it is logged (FR-073).
- *Removed on 2026-12-07 (FR-068a, FR-068c, FR-099):* `INFRAHUB_SYNC_BUILD_INDEX_URL`,
  `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS`, `INFRAHUB_SYNC_BUILD_NETRC_FILE`, `INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS`,
  `INFRAHUB_SYNC_BUILD_WORK_POOL` and `INFRAHUB_SYNC_SOURCE_BUILDS`.
- *Decided on 2026-12-07 (T228), not confirmed by the product owner:* a sync worker reaches the index of
  `urllib3-future` that the lock of `ipfabricsync` names through the additional indexes, and the documentation names
  that index (FR-066, FR-082).

## `adapter_build_jobs` and `build_release_claims` (removed)

Removed on 2026-12-07 (FR-099, decision 1 of 2026-12-05, record 0067; [handoff-2026-12-05.md](./handoff-2026-12-05.md),
"Migration"). `adapter_build_jobs` held each build job, with what it built, its state, its worker and the result of
the install that followed it. `build_release_claims` held the claim of a build job that released the token of an
adapter source to its worker. There is no build job: the Sync API fetches the source during the install request,
with no job, no claim and no worker route (FR-062). The indexes `adapter_build_jobs_building` and
`adapter_build_jobs_source` go with them.

- Both tables were created on this branch and are in no release, so no deployment migrates a value.
- A development database of this branch is started empty (record 0067, migration plan).

## `configuration_version_adapters`

Each adapter version that a configuration version was validated with. Unchanged in shape.

| Column | Type | Rule |
| --- | --- | --- |
| `config_id` | text | With `registry_version`, references `configuration_versions`. |
| `registry_version` | integer | |
| `role` | text | `source`, or `destination` for the destination adapter version that a run validated with. *Decided on 2026-12-08 by the product owner (T278).* The Infrahub adapter of the Sync package gets no `destination` row. |
| `adapter_name` | text | With `adapter_version`, references `adapter_versions`. |
| `adapter_version` | text | |
| `validated_at` | timestamp | |

Rules:

- Primary key `(config_id, registry_version, role, adapter_version)`.
- Inserted, for the active version, in the transaction that creates a configuration version
  (`create_configuration`, `add_configuration_version`), next to `configuration_version_credentials`.
- Inserted when a schedule is created or changed to name the configuration version (FR-026b).
- Inserted by an install, by an account, by bootstrap or by the migration, for each configuration version that it
  validated with no error finding (FR-052). *Changed on 2026-12-07: an activation and a start inserted rows too.*
- Inserted by the process of a run, when the run validated a configuration version that had no row for the
  active version (FR-026a).
- Never updated and never deleted.
- A run reads its source only when a row exists for its configuration version and the version that it loads.
- A source that names `infrahub` or `genericrestapi` gets rows as for any other adapter (FR-022b). *Changed on
  2026-12-07: it got no row.*
- A `destination` row is inserted by the process of a plan or a sync, when it validated its configuration version
  with the active version of an installed destination adapter and found no error in the destination block (T278,
  T281). An install and a registration insert no `destination` row. An apply, a verify and a resume read none: they
  load the version that the plan recorded in `run_adapter_uses`.

## `run_adapter_uses`

What a run loaded. One row for each adapter that a run loaded, the Infrahub adapter included (FR-023).
*Changed on 2026-12-08 (T281):* while the Infrahub adapter is part of the Sync package, no run loads it and no row
names it; a run has a `source` row for an installed source adapter and a `destination` row for an installed
destination adapter.

*Changed on 2026-12-07 (FR-023, FR-093, handoff "Migration"):* a run records the commit SHA and the SHA-256 of the
lock in place of, or next to, the checksum of an adapter file. Which of the two is not known.

| Column | Type | Rule |
| --- | --- | --- |
| `run_id` | text | References `product_runs`. Primary key with `role`. |
| `role` | text | `source`, or `destination` for the destination adapter version that a plan loaded. *Decided on 2026-12-08 by the product owner (T278).* The Infrahub adapter of the Sync package is loaded by no run, so a run whose destination is `infrahub` has no `destination` row. |
| `adapter_name` | text | |
| `adapter_version` | text | |
| `sha256` | text | The checksum of the stored source of the version (T227). |
| `git_commit` | text, null | The commit SHA of the version (T227). Null until T245 records it. |
| `lock_sha256` | text, null | The SHA-256 of the lock of the version (T227). Null until T245 records it. |
| `recorded_at` | timestamp | |

New facts that the row records (FR-023): `git_commit` and `lock_sha256` above. *Decided on 2026-12-07 (T227).*

Rules:

- Written by the process of the run, after the digest of the installed directory matches its manifest and before
  the source is read (FR-027, R10). *Changed on 2026-12-07: it was written after the checksum of the file was
  verified.*
- Holds copies, not references, so that it stays readable after the expiry task removes the stored source (FR-044,
  FR-096).
- A `sync` writes one row for each role, although it loads the context twice.
- Never updated and never deleted. A stage that is executed again for a run, and finds another active version than
  the row states, fails before it imports the adapter (`adapter-version-changed`).
- Verify, apply and resume of a saved plan load the destination adapter version that the plan recorded, also when a
  newer version was installed after the plan (FR-093). *Decided on 2026-12-08 by the product
  owner (T278):* the plan records that version in this table, with the role `destination`, outside the
  checksummed plan content, so the plan checksum and the schema fingerprint of an Infrahub plan do not change. A
  verify, apply or resume whose recorded version was removed is refused with `adapter-version-removed` (by the Sync
  API for a removal by an administrator, and by the worker for any removal), and one whose version this Sync version
  does not run with `adapter-sync-version-unsupported`, and one whose version row holds another checksum than
  the row of the run with `adapter-checksum-mismatch`; the message names the destination adapter. A saved-plan stage of an installed destination whose run has
  no `destination` row is refused with `adapter-version-changed`: the next action is a new plan.
- An unfinished run that uses a version keeps the stored source of that version from the expiry task (FR-096).

## Changes to existing models

- **Package** (`infrahub_sync/configuration/models.py`): unchanged in shape. `source.adapter` and
  `destination.adapter` stay readable; validation gives `adapter-override-not-supported` (FR-024, FR-024a).
- **Run resource**: `adapter`, an object with `name`, `version` and `sha256`, or null. *Changed on 2026-12-07
  (FR-023):* it adds the commit SHA and the SHA-256 of the lock, and the Infrahub adapter. *Decided on 2026-12-07
  (T227):* the fields are `commit` and `lock_sha256`, and `sha256` stays, as the checksum of the stored source. T245
  adds them.
- **Stage failure record**: the failure type `adapter_unavailable`, with the cause code in `reason`, `adapter`
  (`name`, and `version` or null) and, for `adapter-version-not-validated`, `findings` with the `code` and the
  `location` of each finding.
- **Configuration resource**: `adapter`, an object with `name`, `version` (the active version of the adapter that
  the source of the latest configuration version names) and `valid`, or null.
- **Configuration version resource**: `validated_with`, a list of objects with `name` and `version`.
- **Schedule resource**: `waiting_for_adapter_action` (renamed from `waiting_for_adapter_move`) and
  `refused_for_adapter` (FR-026c). *Changed on 2026-12-07 (FR-026c):* the schedule says that it waits for an
  install; an activation no longer repairs a cause. Whether the field keeps its name is not known.
- **Audit event**: the family `adapter`, with the related resource kinds `adapter_version` and `adapter_source`
  (`adapter_package_index` removed on 2026-12-02, second session). The closed set of detail keys holds
  `adapter_version`, `sha256`, `from_adapter_version`, `source_kind`, `git_commit` and `invalid_configurations`.
  No key holds a token or a password. *Changed on 2026-12-07:*
    - `build_job_id` is removed with the build jobs (FR-099);
    - `reserved_name_override` is removed with the reserved names (FR-020, FR-099);
    - the keys for the tag or commit of the request, the directory and the SHA-256 of the lock are not known;
    - an install by bootstrap and by the migration, and the removal of a stored source by the expiry task, are
      recorded (FR-021); the event name of that removal is not known. *Decided on 2026-12-07 (T262):*
      `adapter.removed`, by `sync:expiry`.
- **Mutation receipt**: the resource kinds `adapter_version`, `adapter_install` and `adapter_source`
  (`adapter_package_index` removed on 2026-12-02, second session). The check constraint and the SQLite triggers get
  new names (`infrahub_sync/product_store/store.py:408-441`). *Changed on 2026-12-07 (FR-056, FR-099):*
  `adapter_activation` is removed with the activation. The check constraint is named
  `mutation_receipts_kinds_without_adapter_activation`, and the SQLite triggers
  `mutation_receipts_kinds_without_adapter_activation_insert` and `..._update` (T215). A start replaces the check
  `mutation_receipts_kinds_with_adapter_source` of an earlier build. On PostgreSQL, a start fails while the table
  holds a receipt with the kind `adapter_activation`; no published release wrote one (the activation is not on
  `feature/v3-develop`).
- **Who am I** (`GET /api/me`): *Changed on 2026-12-07 (FR-068b):* the field `source_builds` is removed.

## Which configurations an install validates

The configurations whose latest configuration version has a source that names the adapter, in the order of their
registration. For each: the latest configuration version and each configuration version that a schedule whose
state is not `deleted` names (FR-052). An install by bootstrap or by the migration validates the same set (FR-032).

## The list of maintained adapters

New on 2026-12-07 (FR-032a, record 0068). A data file in the Sync Python package, not a table. It replaces
`/opt/infrahub-sync/image_adapters.json`. Its file name and location in the package are not known. For each
maintained adapter it gives:

- the name;
- the repository address;
- the directory;
- the tag;
- the full commit SHA.

A start fetches by commit SHA; the tag is recorded for display only. The migration replaces an active version only
when it was installed from the address and the directory that the list names for the adapter (FR-032).

## Pending installs and migrations

New on 2026-12-07 (FR-034, FR-097). A start that cannot reach Git or the package index, or whose install is refused,
continues. The adapter list and the health page show the pending install or migration with its cause, and the Sync
API tries again at an interval. How a pending install and its cause are stored, and the interval, are not known.

*Decided on 2026-12-07 (T267), not confirmed by the product owner, and recorded on 2026-12-07 (chunk 11):* the
interval is 300 seconds. A pending install is one row of `adapter_pending_installs` for each adapter:

| Column | Meaning |
|---|---|
| `adapter_name` | The adapter; the key. |
| `kind` | `install` (bootstrap, FR-031) or `migration` (FR-032). |
| `adapter_version`, `tag`, `git_commit` | The version, the tag and the commit of the list of maintained adapters. |
| `cause` | The cause code of the last attempt, or the class name of an unexpected error; never its text. |
| `recorded_at` | The time of the last attempt. |

The Sync API runs the pass at its start and every 300 seconds while a row exists. A pass that installs the version,
or that no longer needs it, removes the row, and so does the transaction of any install that makes a version of the
adapter active. A start creates the adapter source of the listed repository with the name `opsmill` when no adapter
source has its normalized address (T266); its actor, and the actor of the install and of its history entry, is the
reserved `sync:bootstrap`, shown as `Sync (start)`. The bootstrap job does not run the pass: only the Sync API holds
the encryption key of the tokens and the package index settings.

## The objects

*Changed on 2026-12-07 (FR-091, FR-099, record 0067):* no adapter object is written to the object store. The stored
source is a row in PostgreSQL.

- *Removed:* the adapter file, `<prefix>/adapters/<adapter_name>/<adapter_version>/<sha256>/file`.
- *Removed:* the source archive, `<prefix>/adapter-sources/<sha256>/source.zip`.
- The objects that a development stack of this branch wrote under `adapters/` and `adapter-sources/` go with its
  volumes (record 0067, migration plan).
- An adapter source has no object: the Sync API reads the repository for each install.
