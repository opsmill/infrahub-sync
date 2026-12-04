# Data Model: Maintained adapters are registered, not built into Sync

Revised on 2026-11-30 for one active version of each adapter, the history, the kept files, the builds in the
worker, the adapter sources and the package index setting ([spec.md](./spec.md), the two sessions of
2026-11-30). Revised on 2026-12-02 (second session): the package index setting is removed, and the worker reads the
build network from its environment.

## The rule on tables

No column is added to a table that a release or `feature/v3-develop` already holds ([research.md](./research.md),
R6). The tables that this branch created are in no release, and MAY change before the first release (spec.md,
session 2026-11-30, second). `stored_credentials` and the other tables of the base branch stay untouched. Each
table is created with `CREATE TABLE IF NOT EXISTS`, as the tables of spec 027 are.

A development database of this branch that holds an earlier shape of a table of this branch is not upgraded in
place: the product store refuses it, and the developer starts with an empty database. The column
`adapter_history.reserved_name_override` (decision of 2026-12-01) is such a change: a database whose
`adapter_history` lacks it is refused at start-up.

## Summary

| Table | State |
| --- | --- |
| `adapter_versions` | Created on this branch. The columns `signature_state` and `signature_key_id` are dropped. `state = registered` means "the file is kept". |
| `configuration_adapters` | Dropped. |
| `configuration_version_adapters` | Created on this branch. Unchanged in shape; an install, an activation and a start insert rows too. |
| `run_adapter_uses` | Created on this branch. Unchanged. |
| `adapter_active_versions` | New. Which version of each adapter is active. |
| `adapter_history` | New. Each install, activation and activation by a start. |
| `adapter_history_findings` | New. The configurations that were not valid with the version of one history entry. |
| `adapter_sources` | New. Each adapter source: a name, an HTTPS address and an optional encrypted token. |
| `adapter_build_jobs` | New. Each build job, with what it builds and its state. |
| `adapter_package_index` | Removed on 2026-12-02 (second session). It held the main index of the package index setting. |
| `adapter_package_index_extras` | Removed on 2026-12-02 (second session). It held the additional indexes of the package index setting. |

Changed on 2026-12-02 (second session of [spec.md](./spec.md)): the package index setting leaves the Sync API, so
its two tables are removed. They were created on this branch, so the rule on tables allows it. The worker reads the
package indexes of a build from its own environment (see "What the worker reads from its environment").

## `adapter_versions`

One row for each adapter version that Sync has known. The row is never deleted (R7).

| Column | Type | Rule |
| --- | --- | --- |
| `adapter_name` | text | Part of the key. Matches the name in the declaration. |
| `adapter_version` | text | Part of the key. A version as the declaration states it, normalized. |
| `sha256` | text | 64 hexadecimal characters. Never changes for a key. |
| `size_bytes` | integer | Size of the file. |
| `python_tag` | text | `py3` or the tag of the image. |
| `platform` | text | `any`, `linux_x86_64` or `linux_aarch64`. |
| `declaration` | JSON text | The declaration as read from the file. |
| `sync_versions` | text | Copied from the declaration, so that a start can check it without parsing. |
| `libraries` | JSON text | Each carried library with its version, and each requirement of the adapter and of the carried libraries. Read from the file at the install, so that the library checks run again without the object. |
| `origin` | text | `api` (an install by an administrator) or `image` (a start). |
| `state` | text | `registered`: the file is kept. `removed`: the file was removed, by an administrator or automatically (FR-058). |
| `registered_by` | text | Account identifier, or the reserved actor `sync:bootstrap` for `image`. No request acts as this actor, and an answer shows it as `Sync (start)`. |
| `registered_at` | timestamp | The time the version was installed or added. FR-058 orders the kept versions by it. |
| `removed_by` | text, null | Account identifier, or `sync:expiry` for an automatic removal. |
| `removed_at` | timestamp, null | |

Rules:

- Primary key `(adapter_name, adapter_version)`.
- A row with `origin = image` has a `sha256` that the list that the image build wrote named when the start added
  it (FR-032a).
- `state` changes from `registered` to `removed`, and back to `registered` by an install of the same file: it
  requires the same `sha256`, stores the object again, and takes the origin, the account and the time of that
  install (FR-014).
- An install of a `registered` version with the same `sha256` stores no object and changes no column of the row.
- A row is `registered` while its object exists. On removal the row changes first and the object is deleted after
  it.
- The active version of an adapter is always `registered` (FR-043, FR-058).
- No row has the name `infrahub` or `genericrestapi`: both adapters are part of the Sync package (FR-022b, FR-076).
  A row with a name of the list that the image build wrote has the `origin` `image`, or was installed from an
  adapter source whose address is the OpsMill repository at a release tag (FR-020).

## `adapter_active_versions`

New. One row for each adapter that has an installed version.

| Column | Type | Rule |
| --- | --- | --- |
| `adapter_name` | text | Primary key. |
| `adapter_version` | text | With `adapter_name`, references `adapter_versions`. |
| `history_id` | text | The entry of `adapter_history` that made this version active. |
| `updated_at` | timestamp | |

Rules:

- Inserted by the first install or the first start that installs a version of the adapter. Never deleted.
- Changed by an install, an activation or a start (FR-032), in the transaction that writes the history entry, the
  validation rows, the warning and the audit event.
- Every transaction that changes the row, or that reads it to validate a configuration version (registration,
  schedule change, install, activation, removal), locks it first. A removal locks it before it checks that the
  version to remove is not active, so a removal and an activation of the same version never both succeed (FR-042).
- A run reads the row at its start (R10), once for each process.

## `adapter_history`

New. One row for each install, activation and activation by a start (FR-057). Never changed and never deleted.

| Column | Type | Rule |
| --- | --- | --- |
| `history_id` | text | Primary key. |
| `adapter_name` | text | |
| `adapter_version` | text | The version that the action made active. |
| `sha256` | text | The checksum of its file. A copy, so that it stays readable after the file is removed. |
| `action` | text | `install`, `activate` or `start`. |
| `previous_version` | text, null | The version that was active before, or null for the first. |
| `actor` | text | Account identifier, or `sync:bootstrap` for `start`. |
| `reason` | text | The reason of the administrator. For `start`, a fixed text that names the cause (no active version, or the active version cannot run under this Sync release). |
| `source_kind` | text | `archive`, `adapter-source`, `file` (a prebuilt adapter file) or `image`. An activation copies the source of the entry that first installed the version. |
| `source` | JSON text | For `archive`: the SHA-256 of the archive. For `adapter-source`: the name and the address of the adapter source, the tag or commit of the request, the directory and the commit SHA that was built. Copies, so that they stay readable after the adapter source is deleted. Never a token. |
| `build_job_id` | text, null | References `adapter_build_jobs` when a build job produced the file. |
| `invalid_configurations` | integer | The number of configurations that the warning listed (FR-053). |
| `recorded_at` | timestamp | |
| `reserved_name_override` | boolean, default false | True for a prebuilt file installed under a name of the list of the image with the option `allow_reserved_name` (FR-020, decision of 2026-12-01): "prebuilt file under a reserved name". An activation copies it with the source of the entry that first installed the version. A check allows it for `source_kind = file` only. |

Rules:

- Written in the transaction that changes `adapter_active_versions`.
- An install or an activation with `--check` writes no row (FR-055).
- `reserved_name_override` is false when the option was given with a name that is not reserved.

## `adapter_history_findings`

New. The warning of one history entry: each configuration version that was not valid with the version that the
entry made active.

| Column | Type | Rule |
| --- | --- | --- |
| `history_id` | text | References `adapter_history`. |
| `config_id` | text | References `configurations`. |
| `registry_version` | integer | |
| `latest` | boolean | Whether this was the latest version of the configuration at that time. |
| `findings` | JSON text | Each finding with its `severity`, its `code` and its `location`. No message, as in the failure record of a run (R12). |

Rules:

- Primary key `(history_id, config_id, registry_version)`. Written with the history entry. Never changed.
- The answer of an install and of an activation, the build job, the adapter page and the health check read the
  warning from here. The health check counts the configurations of the entry that made each active version active
  and that have no later validation with it (FR-034).

## `adapter_sources`

New. One row for each adapter source (FR-072).

| Column | Type | Rule |
| --- | --- | --- |
| `name` | text | Primary key. The pattern of stored credential names. |
| `address` | text | An HTTPS address with no user, no password, no query and no fragment. |
| `token_key_id` | text, null | The identifier of the key that encrypted the token (chunk 9 of Phase 11). |
| `token_nonce` | text, null | The nonce of the encryption, base64 text. |
| `token_ciphertext` | text, null | The access token, encrypted with the key that encrypts stored credentials (FR-072a), base64 text. Null for a public repository. |
| `created_by` | text | Account identifier. |
| `created_at` | timestamp | |
| `updated_by` | text, null | The account that last changed the token. |
| `updated_at` | timestamp, null | |

Rules:

- `address` never changes: a token is released only for the address stored with it (FR-069). To change the
  address, an administrator deletes the adapter source and creates another.
- A deletion removes the row. It is refused while a build job of the adapter source is `waiting` or `building`
  (FR-072). History entries keep their copy of the name and the address.
- No read route, CLI output or record holds the token; a listing says whether one is set.
- The ciphertext is bound to the name and the address of its row: the associated data of the cipher names them
  (chunk 9 of Phase 11).
- A deletion locks the row first, then reads the build jobs of the adapter source; the creation of a build job of an
  adapter source (T163) takes the same lock first (`adapter_sources.lock_adapter_source`).

## `adapter_package_index` and `adapter_package_index_extras` (removed)

Removed on 2026-12-02 (second session of [spec.md](./spec.md), FR-068, FR-072a). The two tables held the main index
and the additional indexes of the package index setting, with their user names and passwords encrypted with the
key of stored credentials. The product store no longer creates them, and the code that read them goes:

- A development database of this branch keeps the two tables until the developer starts with an empty database;
  the store does not read them and does not drop them.
- No release and no `feature/v3-develop` holds them, so no deployment migrates a value.

## What the build worker reads from its environment

New on 2026-12-02 (second session, FR-068, FR-068c, FR-073a). Sync stores none of these values: the deployment
sets them, and the build worker reads them when it starts. The index settings and the netrc file are on the build
worker only; the proxy and the certificates are on every worker. `adapter_build_jobs.worker_identity` names the
build worker that took the job.

| Value | Where the worker reads it | Where it goes |
| --- | --- | --- |
| The main index | `INFRAHUB_SYNC_BUILD_INDEX_URL`, default `https://pypi.org/simple/` | The download step |
| The additional indexes | `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS`, separated by spaces, in order | The download step |
| The user name and the password of an index | The `machine` entry of the host of the index, in the netrc file that `INFRAHUB_SYNC_BUILD_NETRC_FILE` names | The environment of the one `uv` process that reads that index (`UV_INDEX_BUILD_USERNAME`, `UV_INDEX_BUILD_PASSWORD`) |
| The proxy | `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY` and their lower-case forms | The environment of each `uv` process and each `git` process, unchanged |
| The certificates | The files of `INFRAHUB_SYNC_CA_CERTIFICATES`, mounted at `INFRAHUB_SYNC_CA_DIRECTORY` | One bundle, given to `uv` as `SSL_CERT_FILE` and to `git` as `GIT_SSL_CAINFO` |

Rules:

- Each index address is HTTPS, with no user, no password, no query and no fragment; no address is named twice. A
  value that breaks a rule, or a netrc file that cannot be read, ends each build job that the worker takes with
  `adapter-build-worker-settings-invalid`; the log names the variable, never its value.
- No log line, event, failure record or history entry holds a user name, a password or a proxy value. The output of
  `uv` and `git` is redacted of them before it is logged.
- `adapter_build_jobs.cause_address` names the address of an index, never a proxy.
- The Sync API reads `INFRAHUB_SYNC_SOURCE_BUILDS` (FR-068a); it is not stored either.

## `adapter_build_jobs`

New. One row for each build job.

| Column | Type | Rule |
| --- | --- | --- |
| `build_job_id` | text | Primary key. |
| `source_kind` | text | `archive` or `adapter-source`. |
| `archive_sha256` | text, null | For `archive`: the checksum of the source archive, which is also its object key. |
| `adapter_source_name` | text, null | For `adapter-source`: the name of the adapter source. |
| `adapter_source_address` | text, null | A copy of its address when the job was created. |
| `git_reference` | text, null | The tag or commit of the request. |
| `directory` | text, null | The directory of the repository that holds the project, or null for its root. |
| `git_commit` | text, null | The commit SHA that the worker read. |
| `state` | text | `waiting`, `building`, `built` or `failed`. |
| `check` | boolean | True for a job that runs `--check` on an adapter source (FR-055). |
| `cause` | text, null | For `failed`: the cause code (contracts/http-api.md, "Build job causes"). |
| `reason` | text | The reason of the install, copied to the history entry. |
| `adapter_name` | text, null | Known once the declaration is read: at the creation of a job of a source archive, whose declaration the Sync API reads first; by the worker otherwise. |
| `adapter_version` | text, null | |
| `sha256` | text, null | The checksum of the adapter file, for `built`. |
| `history_id` | text, null | The history entry of the install that followed the build. |
| `requested_by` | text | Account identifier. |
| `requested_at` | timestamp | |
| `started_at` | timestamp, null | |
| `ended_at` | timestamp, null | |
| `worker_identity` | text, null | The worker that took the job. |
| `deadline_at` | timestamp, null | The time of the take plus the time limit of the build of the worker (`INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS`). When the job enters its install step, the worker sets it again to that time plus the same limit, in a compare-and-set on the state and the worker (chunk 8 of Phase 11). |
| `cause_library` | text, null | For `failed`: the library that the message of the cause names. |
| `cause_library_version` | text, null | For `failed`: its version. |
| `cause_address` | text, null | For `failed`: the address of the package index that the message names (no user, no password, never a proxy). |
| `install_result` | JSON text, null | For `built`: the status and the body of the answer of the install that followed the build, or of its refusal (an error envelope). |

Rules:

- `state` moves `waiting` → `building` → `built` or `failed`, or `waiting` → `failed`, and never back.
- A job whose worker disappears while it is `building` ends `failed` with `adapter-build-worker-lost`. No other
  worker takes it (FR-074). A job still `building` when its `deadline_at` passed by the grace period of the liveness
  reconciler ends the same way, even when the work pool gives no detail of its workers.
- When the orchestrator does not confirm the flow run of a new job, the Sync API ends the job `failed` with
  `adapter-build-not-taken` at once, unless a worker took it meanwhile (chunk 8 of Phase 11).
- A `waiting` job that no worker took within three time limits of a build ends `failed` with
  `adapter-build-not-taken`; its `started_at` and `worker_identity` stay null.
- The worker ends a job `built` after the install that follows the build, in one statement with `install_result`
  and `history_id` (when the install wrote an entry), so a `built` job always holds the result of its install.
- The message of a `failed` job is a fixed text of Sync for its cause, with `cause_library` and its version or
  `cause_address` when the cause names one (contracts/http-api.md).
- `--check` on a source archive creates no build job. `--check` on an adapter source creates a job with
  `check = true`, which builds nothing and stores no version, no file and no history entry (FR-055).
- Holds no token, no password, no output of a process and no content of a file.
- A source archive is stored in the object store under `adapter-sources/<archive_sha256>/archive`.

## `configuration_version_adapters`

Each adapter version that a configuration version was validated with. Unchanged in shape.

| Column | Type | Rule |
| --- | --- | --- |
| `config_id` | text | With `registry_version`, references `configuration_versions`. |
| `registry_version` | integer | |
| `role` | text | `source`. |
| `adapter_name` | text | With `adapter_version`, references `adapter_versions`. |
| `adapter_version` | text | |
| `validated_at` | timestamp | |

Rules:

- Primary key `(config_id, registry_version, role, adapter_version)`.
- Inserted, for the active version, in the transaction that creates a configuration version
  (`create_configuration`, `add_configuration_version`), next to `configuration_version_credentials`.
- Inserted when a schedule is created or changed to name the configuration version (FR-026b).
- Inserted by an install, an activation and a start, for each configuration version that they validated with no
  error finding (FR-052).
- Inserted by the process of a run, when the run validated a configuration version that had no row for the
  active version (FR-026a).
- Never updated and never deleted.
- A run reads its source only when a row exists for its configuration version and the version that it loads.
- A source that names `infrahub` or `genericrestapi` gets no row (FR-022b).

## `run_adapter_uses`

What a run loaded. One row for each run that loaded a source adapter from an adapter file. Unchanged.

| Column | Type | Rule |
| --- | --- | --- |
| `run_id` | text | References `product_runs`. Primary key with `role`. |
| `role` | text | `source`. |
| `adapter_name` | text | |
| `adapter_version` | text | |
| `sha256` | text | The checksum that the run verified. |
| `recorded_at` | timestamp | |

Rules:

- Written by the process of the run, after the checksum is verified and before the source is read (R10).
- Holds copies, not references, so that it stays readable after a removal (FR-044).
- A `sync` writes one row, although it loads the context twice.
- Never updated and never deleted. A stage that is executed again for a run, and finds another active version than
  the row states, fails before it imports the adapter (`adapter-version-changed`).

## Changes to existing models

- **Package** (`infrahub_sync/configuration/models.py`): unchanged in shape. `source.adapter` and
  `destination.adapter` stay readable; validation gives `adapter-override-not-supported` (FR-024, FR-024a).
- **Run resource**: `adapter`, an object with `name`, `version` and `sha256`, or null.
- **Stage failure record**: the failure type `adapter_unavailable`, with the cause code in `reason`, `adapter`
  (`name`, and `version` or null) and, for `adapter-version-not-validated`, `findings` with the `code` and the
  `location` of each finding.
- **Configuration resource**: `adapter`, an object with `name`, `version` (the active version of the adapter that
  the source of the latest configuration version names) and `valid`, or null.
- **Configuration version resource**: `validated_with`, a list of objects with `name` and `version`.
- **Schedule resource**: `waiting_for_adapter_action` (renamed from `waiting_for_adapter_move`) and
  `refused_for_adapter` (FR-026c).
- **Audit event**: the family `adapter`, with the related resource kinds `adapter_version` and `adapter_source`
  (`adapter_package_index` removed on 2026-12-02, second session). The closed set of detail keys holds `adapter_version`, `sha256`,
  `from_adapter_version`, `source_kind`, `git_commit`, `build_job_id`, `invalid_configurations` and
  `reserved_name_override` (true only on the event of an install of a prebuilt file under a reserved name with the
  option `allow_reserved_name` and of an activation of such a version; absent otherwise, decision of 2026-12-01).
  No key holds a token or a password.
- **Mutation receipt**: the resource kinds `adapter_version`, `adapter_install`, `adapter_activation` and
  `adapter_source` (`adapter_package_index` removed on 2026-12-02, second session). The check constraint and the
  SQLite triggers get new names (`infrahub_sync/product_store/store.py:408-441`).

## Which configurations an install validates

The configurations whose latest configuration version has a source that names the adapter, in the order of their
registration. For each: the latest configuration version and each configuration version that a schedule whose
state is not `deleted` names (FR-052).

## The objects

- Adapter file: `<prefix>/adapters/<adapter_name>/<adapter_version>/<sha256>/file`. Written once, with
  `if_absent`. Deleted after the row is set to `removed`. Read by the worker with the bounded read and the size and
  SHA-256 checks that run artifacts use.
- Source archive: `<prefix>/adapter-sources/<sha256>/source.zip`. Written by the Sync API, with `if_absent`. Read
  by the worker of the build job with the same checks.
- An adapter source has no object: the worker reads the repository for each build job.
