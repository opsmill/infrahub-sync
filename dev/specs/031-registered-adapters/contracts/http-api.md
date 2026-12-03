# Contract: HTTP API

Revised on 2026-11-30 for one active version of each adapter, the install from a source, the activation, the
history, the removal of a kept version, the adapter sources and the package index setting ([spec.md](../spec.md),
the two sessions of 2026-11-30). The move route (`POST /api/adapters/{name}/versions/{version}/move`) and the
registration route (`POST /api/adapters`) are removed.

Changed on 2026-12-02 (second session of [spec.md](../spec.md)): the routes of the package index setting are
removed, the release route of a build job answers the token of an adapter source only, the two install routes from
a source are refused in prebuilt-only mode, and `GET /api/me` says whether source builds are on.

All routes are under `/api`, in the `v3-unstable` API. Errors use the service error envelope
(`ServiceAPIError`: status, code, message, details). A mutation needs `Idempotency-Key`.

## Read routes (any account)

### `GET /api/me`

Unchanged, plus one field (FR-068b, second session of 2026-12-02):

```json
{"actor": "admin", "administrator": true, "approval_required": false, "source_builds": true}
```

- `source_builds` is the value of `INFRAHUB_SYNC_SOURCE_BUILDS` that the Sync API read when it started: `true`
  unless the variable says `false` (FR-068a). Every signed-in account reads it.
- The CLI reads it before `adapters install DIRECTORY` and `adapters install --source`, and the Adapters page reads
  it with the administrator level (contracts/web-interface.md).
- Why this route: it already returns `approval_required`, a deployment setting that clients read to decide what to
  offer. `GET /api/adapters` is a paged list, and `GET /api/health` answers without sign-in and reports a status.

### `GET /api/adapters`

Lists the adapters, one item for each adapter. Paged with the cursor of ADR 0032.

Query: `name` (optional), `limit`, `cursor`.

Each item:

```json
{
  "name": "netbox",
  "active": {
    "version": "1.5.0",
    "sha256": "…",
    "origin": "api",
    "origin_text": "installed by an administrator",
    "source": {"kind": "adapter-source", "adapter_source": "opsmill", "address": "https://github.com/opsmill/infrahub-sync", "reference": "adapters/netbox/1.5.0", "directory": "adapters/netbox", "commit": "…"},
    "supports_this_sync_version": true,
    "activated_by": "admin",
    "activated_at": "2026-11-30T10:00:00Z",
    "reserved_name_override": false
  },
  "kept_versions": ["1.4.0", "1.5.0", "1.6.0.dev0+g3f9a1c2e"],
  "newer_maintained_version": "1.6.0.dev0+g3f9a1c2e",
  "configurations": 40
}
```

- `origin` is `image` or `api`. `origin_text` is "from the Sync image" or "installed by an administrator"
  (decision F).
- `source.kind` is `archive`, `adapter-source`, `file` or `image`. `adapter_source`, `address`, `reference`,
  `directory` and `commit` are set for `adapter-source` only, as the history entry copied them; `sha256` of the
  archive is set for `archive` only. `source` holds no token.
- `newer_maintained_version` is the version that a start added and that is ordered after the active version, or
  null (decision E).
- `configurations` counts the configurations whose latest configuration version names the adapter.
- `activated_by` shows `Sync (start)` for an activation by a start.
- `reserved_name_override` is true when the history entry that made the version active records a prebuilt file
  installed under a reserved name with the option `allow_reserved_name` (FR-020, decision of 2026-12-01).

### `GET /api/adapters/{name}`

The item above, plus `versions` (each kept and removed version, in the shape of the next route without
`declaration`) and `configurations_not_valid`: each configuration listed by the history entry that made the
active version active and that has no later validation with it, as `{config_id, name, registry_version}`.
`404 adapter-not-found` when the adapter has no version.

### `GET /api/adapters/{name}/versions/{version}`

In the routes that name `{version}`, the Sync API reads the version in its normal form. A text that is not a
version, such as one with a control character, is answered `404 adapter-version-not-found` before any receipt,
audit event or log line, so the text is never recorded.

```json
{
  "name": "netbox",
  "version": "1.5.0",
  "state": "registered",
  "kept": true,
  "active": true,
  "origin": "api",
  "sha256": "…",
  "size_bytes": 1234567,
  "python_tag": "py3",
  "platform": "any",
  "sync_versions": ">=3.0.0a6,<4",
  "supports_this_sync_version": true,
  "registered_by": "admin",
  "registered_at": "2026-11-24T10:00:00Z",
  "declaration": {}
}
```

- `kept` is true while the file is in the object store (`state = registered`).
- `declaration` is the document of the file as Sync read it, with every field of the format.
- The field `signature_state` and the field `used_by` are removed.

### `GET /api/adapters/{name}/history`

The history of one adapter, newest first. Paged with the cursor of ADR 0032.

```json
{
  "items": [
    {
      "history_id": "…",
      "action": "install",
      "version": "1.5.0",
      "previous_version": "1.4.0",
      "sha256": "…",
      "actor": "admin",
      "recorded_at": "2026-11-30T10:00:00Z",
      "reason": "NetBox adapter fix",
      "source": {"kind": "archive", "sha256": "…"},
      "build_job_id": "…",
      "invalid_configurations": 1,
      "file_kept": true,
      "reserved_name_override": false
    }
  ],
  "next_cursor": null
}
```

- `action` is `install`, `activate` or `start`. For `start`, `actor` is `Sync (start)` and `reason` names why
  the start activated the version.
- `file_kept` is false once the file of the version was removed. The entry stays (FR-057).
- `reserved_name_override` is true for the install of a prebuilt file under a reserved name with the option
  `allow_reserved_name`, and for each activation of such a version, which copies the source of its install
  (decision of 2026-12-01). The CLI shows such a source as "file under a reserved name".

### `GET /api/adapter-builds/{build_job_id}`

The state of one build job (FR-062). Any account can read it.

```json
{
  "build_job_id": "…",
  "state": "built",
  "cause": null,
  "message": null,
  "adapter": {"name": "netbox", "version": "1.5.0", "sha256": "…"},
  "source": {"kind": "adapter-source", "adapter_source": "opsmill", "address": "https://github.com/opsmill/infrahub-sync", "reference": "adapters/netbox/1.5.0", "directory": "adapters/netbox", "commit": "…"},
  "check": false,
  "requested_by": "admin",
  "requested_at": "…",
  "started_at": "…",
  "ended_at": "…",
  "install": null
}
```

- `state` is `waiting`, `building`, `built` or `failed`.
- `cause` and `message` are set for `failed` (see "Build job causes"). `message` is a fixed text of Sync for the
  cause, with the name and the version of a library when the cause names one. It holds no output of a process
  and no credential.
- `install` is null until the install that follows the build ends. It then holds the answer of the install
  (`POST /api/adapters/install/file`, `201`), or the refusal of the install as an error envelope.
- `404 adapter-build-not-found`.

## Mutations (administrator level)

Each refuses another account with `403 forbidden` and records the refusal as an event, as the stored
credential routes do. A `reason` is required for an install, an activation and a removal: 1 to 512
characters, printable and trimmed. A reason that holds a secret of the process or the prefix of a token answers
`422 secret-parameter-refused`.

### The answer of an install and of an activation

```json
{
  "adapter": {"name": "netbox", "version": "1.5.0", "sha256": "…"},
  "previous_version": "1.4.0",
  "check": false,
  "history_id": "…",
  "configurations_not_valid": [
    {
      "config_id": "…",
      "name": "netbox-lab",
      "versions": [
        {"registry_version": 3, "latest": true, "schedules": []},
        {"registry_version": 2, "latest": false, "schedules": [{"schedule_id": "…", "name": "nightly"}]}
      ],
      "findings": [{"registry_version": 3, "severity": "error", "code": "unknown-setting", "location": "/configuration/source/settings/x"}]
    }
  ],
  "summary": {"validated": 40, "not_valid": 1},
  "libraries_checked": true,
  "reserved_name_override": false
}
```

- `configurations_not_valid` is the warning of FR-053. A configuration is listed when one of the versions that
  the install validated (the latest, and each one that a schedule that is not deleted names) has an error
  finding. `versions` lists those versions, the highest first. A finding holds no message and no value of a
  setting.
- A stored version that sets `source.adapter` has the finding `adapter-override-not-supported`. A stored version
  that this Sync cannot read as a package has one finding, `credential-format-removed` or
  `configuration-version-invalid`.
- With `check`, `history_id` is null, no active version changes, and no version, file or history entry is stored
  (FR-055). For a source archive or an adapter source, `check` reads only the declaration, runs no build, and
  answers with `libraries_checked: false` and `adapter.sha256` null. A check of a source archive stores no build
  job; a check of an adapter source stores the record of the job that ran it, marked as a check.
- `reserved_name_override` is true when an install of a prebuilt file was accepted under a reserved name because of
  the option `allow_reserved_name`, also with `check`, and for an activation of such a version. It is false
  otherwise, also when the option was given with a name that is not reserved (decision of 2026-12-01).

### `POST /api/adapters/install/file`

Installs a prebuilt adapter file (FR-063).

- Body: the bytes of the file. `Content-Type: application/zip`.
- Query: `reason` (required), `check` (optional, `true` or `false`), `allow_reserved_name` (optional, `true` or
  `false`, default `false`; decision of 2026-12-01).
- Headers: `Idempotency-Key`. The fingerprint of the receipt holds `allow_reserved_name` when it is true, so the
  same key with another value of the option is `409 idempotency-conflict` once an install was accepted.
- `201` with the answer of an install when a new version became active, or when a removed version was stored again
  with the same checksum.
- `200` with the answer of an install when the version is already known with the same checksum: no object is
  stored. When it is not the active version, the install makes it active, validated and warned the same way. When
  it is the active version, nothing changes and `history_id` is null.
- `413 adapter-file-too-large` as soon as the body passes the file limit. A `Content-Length` above the limit is
  refused before a byte of the body is read.
- `422 adapter-name-reserved` when the declaration names `infrahub` or `genericrestapi`, with or without
  `allow_reserved_name`, or a name of the list that the image build wrote without `allow_reserved_name` (FR-020).
  The message names the reserved name, and for a name of the list it names the option.
- With `allow_reserved_name=true`, a name of the list that the image build wrote is accepted: the administrator
  takes the origin of the file on trust. The history entry, the event `adapter.installed` and the answer hold
  `reserved_name_override: true`, and the Sync API writes a warning log line with the name, the version and the
  checksum. With a name that is not reserved, the option changes nothing. The other install routes do not take
  the option: a source archive or an adapter source under a reserved name stays refused.
- `422` with one of the codes of [adapter-file.md](./adapter-file.md) for a file that is refused. A file that
  passes the limit on the unpacked size or on the members is refused with `422 adapter-file-too-large`: only the
  size of the body answers `413`.
- `409 adapter-version-exists` when the name and version is known with another checksum. Sync checks this before
  it stores the file.
- `503 object-store-unavailable` when the file cannot be stored. Nothing is recorded, and no event is written.
- `403 forbidden` is answered before a byte of the body is read.
- A refusal writes the event `adapter.install_refused`, with the code in `cause` and, once they are known, the
  checksum, the name and the version.
- The Sync API reads the bytes and the metadata of the file. It does not import, run or unpack the file.

The row of the version is written, after the object is stored, in one transaction with the history entry, the
change of the active version, the validation rows, the warning and the event. A failure between the object and
the transaction leaves an object with no row; no run reads it, and the next install of the same checksum finds it
present and goes on.

After that transaction, Sync removes the files of the versions that FR-058 no longer keeps (see "Automatic
removal").

### `POST /api/adapters/install/source`

Installs from a source archive (FR-060, FR-062).

- Body: the bytes of the source archive. `Content-Type: application/zip`. The archive rules are in
  [adapter-file.md](./adapter-file.md), "The source archive".
- Query: `reason` (required), `check` (optional).
- Headers: `Idempotency-Key`.
- `202` with the build job (the shape of `GET /api/adapter-builds/{build_job_id}`), in the state `waiting`. The
  Sync API stores the archive and the job, and starts the job. It does not build (FR-062).
- With `check`: `200` with the answer of an install; no archive and no job is stored (FR-055).
- Before it stores anything, the Sync API reads `uv.lock` and the declaration of the archive as data and refuses:
    - `422 adapter-source-invalid` when the archive breaks a rule of "The source archive"; `details.field` names
      the member or the rule;
    - `422 adapter-source-lock-missing` when the archive holds no `uv.lock` (FR-060);
    - `422 adapter-source-local-path` when the lock takes a library that the file would carry from a local path.
      The message names the library and says to publish it to the package index (FR-075);
    - `422 adapter-source-installer-arguments` when the project states `installer-arguments` (FR-066);
    - `422 adapter-name-reserved` (FR-020).
- `422 adapter-source-builds-disabled` in prebuilt-only mode (`INFRAHUB_SYNC_SOURCE_BUILDS=false`, FR-068a), with
  or without `check`, after the administrator level and before a byte of the body is stored. The message names the
  prebuilt adapter file, `infrahub-sync adapters build` and `POST /api/adapters/install/file`. Written as
  `adapter.install_refused`. *Changed on 2026-12-02 (second session): it was the value `none` of the package index
  setting, and a check was answered.*
- `413 adapter-source-too-large` as soon as the body passes the limit of a source archive.
- `503 object-store-unavailable` when the archive cannot be stored.

### `POST /api/adapters/install/adapter-source`

Installs from an adapter source (FR-061).

```json
{"adapter_source": "opsmill", "reference": "adapters/netbox/1.5.0", "directory": "adapters/netbox", "reason": "NetBox adapter fix", "check": false}
```

- Headers: `Idempotency-Key`. A repeat with the same key and the same body answers the first job; the same key
  with another body answers `409 idempotency-conflict`.
- `adapter_source` names an adapter source; `404 adapter-source-not-found` otherwise, with the name in
  `details.name`, written as `adapter.install_refused`. The request carries no token and no address: the body
  refuses any other field (`422 request-invalid`).
- `reference` is a tag name or a full commit SHA of 40 lower-case hexadecimal characters. A tag name starts with a
  letter or a digit, holds letters, digits, `.`, `_`, `+`, `-` and `/`, at most 255 characters, no `..`, no `//`,
  no part that starts with `.`, and does not end with `/`, `.` or `.lock` (chunk 10 of Phase 11). `directory` is
  optional: a relative path in the repository whose parts hold letters, digits, `.`, `_`, `+` and `-`, with no
  empty, `.` or `..` part, at most 1024 characters; without it the project is at the root of the repository. A
  value outside these rules answers `422 request-invalid` and records nothing.
- The Sync API takes the lock of the adapter source (`adapter_sources.lock_adapter_source`) and records the job in
  the same transaction, with a copy of the address of the row, so a deletion of the adapter source and a new job
  never both pass. It reads no repository.
- The worker reads the repository with `git` (FR-079) at the address that the job copied, with the token that the
  Sync API releases for that address (FR-069): a reference of 40 hexadecimal characters is a commit, any other
  must be a tag of the repository (`refs/tags/<reference>`; a branch is not read). It reads the tree of the commit
  below the directory and records the commit SHA in `git_commit`.
- A reserved name (FR-020) is accepted only when the address that the job copied is the OpsMill repository,
  `https://github.com/opsmill/infrahub-sync`, and `reference` is a release tag of that repository; the history
  records the commit that the tag resolves to. Any letter case of the scheme and of the host, one trailing `/` and
  one trailing `.git` (also `.git/`) are the same repository, so the clone address
  `https://github.com/opsmill/infrahub-sync.git` counts; the path is compared as written otherwise. Only this
  decision reads the equivalence: the stored address, the address that `git` reads and the binding of the token stay
  as written. A release tag is any tag of that repository: only OpsMill creates a tag there (chunk 10 of Phase 11).
  A commit identifier alone, or another address (a fork, another host, another path, a port, a user, a query or a
  fragment), ends the build job `failed` with `adapter-name-reserved`.
- `202` with the build job. `422 adapter-source-builds-disabled` in prebuilt-only mode, as above, with or without
  `check`, and no job is recorded: a check reads the repository over the network (FR-055, FR-068a). *Changed on
  2026-12-02 (second session): a check was accepted with the value `none` of the package index setting.*
- With `check`: the check runs on a worker as a job, whose record is stored with `check = true` (third session of
  2026-11-30). The job reads the declaration and the lock, validates the configurations, builds nothing, and
  stores no version, no file and no history entry. It ends `built` with no `sha256`; its `install` holds the answer
  of an install with `check: true`, `history_id: null` and `libraries_checked: false`. `202` with the job, as for an
  install.
- The refusals that need the files of the repository (`adapter-source-local-path`,
  `adapter-source-installer-arguments`, `adapter-name-reserved`, `adapter-source-lock-missing`) end the build job
  `failed` with that code. The read ends it with `adapter-git-unavailable` (the repository cannot be read, refuses
  the token, or answers with a redirect, which `git` does not follow), `adapter-git-reference-not-found` or
  `adapter-source-directory-not-found`.

### `POST /api/adapters/{name}/activate`

Makes a kept version active (FR-056): an earlier one, a newer one, or a version that a start added. There is no
rollback route.

```json
{"version": "1.4.0", "reason": "1.5.0 breaks netbox-lab", "check": false}
```

- `200` with the answer of an install.
- `404 adapter-version-not-found`.
- `409 adapter-version-not-kept` when the file of that version was removed.
- `409 adapter-version-active` when that version is active already.
- `422 adapter-sync-version-unsupported`, `422 adapter-library-version`, `422 adapter-library-provided` or
  `422 adapter-library-missing` when the version cannot run under this Sync release. `details.findings` holds the
  code and the message of each finding.
- No build and no object is read: the checks use the stored row (FR-056).
- Writes `adapter.activated` with the account, or `adapter.activation_refused` with the code in `cause`.

### `DELETE /api/adapters/{name}/versions/{version}`

Removes the file of a kept version that is not active (FR-042).

- Query: `reason`, required. A DELETE request carries it in the query, as the deletion of an account does.
- Headers: `Idempotency-Key`.
- `200` with the version, `"state": "removed"`.
- `409 adapter-version-active` when the version is active. The message names `adapters activate` and the
  install (FR-043).
- `404 adapter-version-not-found`.
- Removing a removed version returns `200` and changes nothing: no event is written.
- An accepted removal writes `adapter.removed` with the reason. A refusal writes `adapter.removal_refused`.
- The transaction locks the row of `adapter_active_versions`, then the row of the version, checks that the version
  is not active, sets the state and writes the event. The object is deleted after that transaction. When the
  object store cannot delete it, the answer is still `200`, one log line names the version, and the object is left.
- The removal changes no history entry.

The race of the earlier contract, where a registration and a removal of the same file at the same moment left a
version with no object, is closed: both lock the row of `adapter_active_versions` of the adapter. A removal and an
activation of the same version lock it too, so they never both succeed (FR-042).

### Automatic removal

After a transaction that makes a version active, Sync keeps, for that adapter, the files of the five versions
installed or added most recently (ordered by `registered_at`, including the versions that a start added), and the
file of the active version in addition: at most six files (FR-058). It removes the file of each other
`registered` version, the oldest first: it sets the row to `removed` with `removed_by = sync:expiry`, writes the
event `adapter.removed` with the reason `kept-versions-limit`, and deletes the object.

## Adapter sources (administrator level)

### `GET /api/adapter-sources` and `GET /api/adapter-sources/{name}`

Each item: `name`, `address`, `token_set` (true or false), `created_by`, `created_at`, `updated_by`,
`updated_at`. Never the token. Only an administrator reads them.

### `POST /api/adapter-sources`

```json
{"name": "opsmill", "address": "https://github.com/opsmill/infrahub-sync", "token": null}
```

- `201` with the item. `409 adapter-source-exists` for a known name.
- `422 adapter-source-address-invalid` for an address that is not HTTPS, or that holds a user, a password, a query
  or a fragment.
- `422 adapter-source-token-invalid` for a token that holds a character that is not printable, such as a line
  break or a tab. The message does not quote the token.
- The token is encrypted with the key of stored credentials before it is written (FR-072a). It is not in the
  answer, the event or any log line. Writes `adapter.source_created`.

### `POST /api/adapter-sources/{name}/token`

Changes the token. Body: `{"token": "…"}`, or `{"token": null}` to remove it. `200` with the item.
`422 adapter-source-token-invalid` for a token that holds a character that is not printable. Writes
`adapter.source_token_changed`. The address does not change: to change it, delete the adapter source and create
another.

### `DELETE /api/adapter-sources/{name}`

`204`, and the event `adapter.source_deleted`. `409 adapter-source-in-use` while a build job of it is `waiting`
or `building` (FR-072).

## The package index setting (removed)

Removed on 2026-12-02 (second session of [spec.md](../spec.md), FR-068): `GET` and `PUT /api/adapter-package-index`,
`POST` and `DELETE /api/adapter-package-index/additional-indexes`, their codes `adapter-package-index-invalid`,
`adapter-package-index-exists` and `adapter-package-index-not-found`, and their events. A request to one of these
paths answers `404`, as any unknown path does. The deployment sets the package indexes of a build in the
environment of each worker: `INFRAHUB_SYNC_BUILD_INDEX_URL`, `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` and
`INFRAHUB_SYNC_BUILD_NETRC_FILE` (contracts/cli.md, "Environment of the deployment").

## Worker routes

### `POST /api/worker/adapter-builds/{build_job_id}/credentials`

Releases the access values of one build job to the `worker` account (FR-069), as
`POST /api/worker/runs/{run_id}/credentials` releases those of a run.

- Releases only the token of the adapter source that the job names, with the address stored with it; the worker
  sends it to no other address. *Changed on 2026-12-02 (second session): the user names and passwords of the
  indexes are no longer released; the worker reads them from its netrc file (FR-068).*
- The worker asks for every job, also a job of a source archive, whose answer holds no value, so that
  prebuilt-only mode can stop it (FR-068a, FR-069).
- `422 adapter-source-builds-disabled` in prebuilt-only mode, for every job, a check included. The worker ends the
  job `failed` with that cause before any download.
- Only to the `worker` account, only while the job is `building`, and only to a request whose `worker_identity`
  is the one that the job recorded when a worker took it. Every worker shares the one `worker` account and its
  token, so `worker_identity` is not a proof of which worker asks: a holder of the worker token who knows the
  worker identity of a `building` job receives its values. This is an accepted limit of the shared worker account;
  a separate credential for each worker is out of scope for spec 031 (FR-069, session of 2026-12-02).
- The answer holds the token. No log line, event, failure record or history entry holds it. The worker passes it
  to the read of the repository only, never to the download step or the build process, and discards it after the
  build (FR-067a, FR-073).
- This route needs the amendment of principle VI to version 2.2.0 (FR-049a), in the same change (record 0064); the
  narrowed exception of FR-049c keeps it for the token only.
- Body: `{"worker_identity": "<the identifier of the worker in the work pool>"}`, as the job records it when the
  worker takes it (chunk 9 of Phase 11).
- Answer (chunk 9 of Phase 11, changed on 2026-12-02, second session):

  ```json
  {
    "build_job_id": "…",
    "adapter_source": {"name": "private", "address": "https://git.example.com/adapters.git", "token": "…"}
  }
  ```

  `adapter_source` is null for a job of a source archive; `token` is null for a public repository. The fields
  `package_index` and `additional_indexes` are removed.
- `404 adapter-build-not-found`; `409 adapter-build-not-in-progress` when the job is not `building` or another
  worker took it; `422 adapter-source-not-found` when the adapter source of the job is gone or has another
  address; `500 adapter-access-undecryptable` with `details.kind` `adapter-source` and `details.name`, for a token
  written under another key; `503 credential-key-not-configured`. The kind `package-index` is removed.
- Writes `adapter.build_access_released` with the build job, the adapter source and its address, and no value.

### The build job of the worker

The worker reports the states of a build job and the result through the product database, as it reports a run.
The plan states how a worker takes a job ([plan.md](../plan.md)): a flow run of the service deployment with the
one parameter `build_job_id`, which the admission rule of the worker admits unchanged (it reads no parameter).
*Changed on 2026-12-02 (second session, FR-068c): a build job is a flow run of the build deployment, bound to the
work pool of `INFRAHUB_SYNC_BUILD_WORK_POOL`, and only a worker started with `--role build` admits it; a worker
started with `--role sync` admits no flow run with `build_job_id`. The release route below answers only the
worker identity that took the job, which is a build worker. With no build worker, the job ends
`adapter-build-not-taken`.*
The worker ends the job `built` after the install, with the result of the install, so `install` of
`GET /api/adapter-builds/{build_job_id}` is set for every `built` job that is not a check.

### Build job causes

| Cause code | When |
| --- | --- |
| `adapter-source-invalid` | The source breaks a rule of "The source archive", or the Git tree does. |
| `adapter-source-lock-missing` | The project holds no `uv.lock`. |
| `adapter-source-lock-unreadable` | The lock cannot be read, or does not agree with `pyproject.toml`. |
| `adapter-source-local-path` | The lock takes a library that the file would carry from a local path, a Git repository or an address. The message names the library and says to publish it to the package index (FR-075). |
| `adapter-name-reserved` | The declaration names `infrahub` or `genericrestapi`, or a name of the list of the image while the source is not a release tag of the OpsMill repository and is not a prebuilt file sent with `allow_reserved_name` (FR-020). |
| `adapter-source-installer-arguments` | The project states `installer-arguments` (FR-066). The message names the worker setting `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` as the way to add an index. |
| `adapter-source-compiled-code` | The package of the adapter holds compiled code. The message says that an adapter with compiled code of its own is not supported in 3.0 (FR-067). |
| `adapter-library-no-wheel` | The package index holds no wheel of a library of the lock for the target (FR-065). |
| `adapter-library-hash-mismatch` | A wheel has another SHA-256 than the lock records. |
| `adapter-library-no-hash` | The lock records a library with no SHA-256. |
| `adapter-package-index-unavailable` | The main index or an additional index cannot be reached, directly or through the proxy, or refuses the user name and password of the netrc file. The message names the address of the index, never the proxy. |
| `adapter-git-unavailable` | The repository of the adapter source cannot be read, directly or through the proxy, or refuses the token. |
| `adapter-source-directory-not-found` | The directory of the request does not exist at the commit. |
| `adapter-git-reference-not-found` | The tag or commit does not exist in the repository. |
| `adapter-build-timeout` | The build passed its time limit. Every process that it started was ended. |
| `adapter-build-worker-lost` | The worker that took the job disappeared, or the job was still `building` after its deadline and the grace period. No other worker takes it; the administrator sends the install again (FR-074). |
| `adapter-build-not-taken` | No worker took the `waiting` job within three time limits of a build (`INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS`). The administrator sends the install again. |
| `adapter-source-builds-disabled` | The Sync API was in prebuilt-only mode (FR-068a) when the worker asked for the access values of the job, a check included. *Changed on 2026-12-02 (second session): it was the value `none` of the package index setting, and a check ran.* |
| `adapter-build-worker-settings-invalid` | The worker that took the job cannot run it: a setting of the adapter files or of the build on the worker (`INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS`, `INFRAHUB_SYNC_ADAPTER_*`, `INFRAHUB_SYNC_BUILD_INDEX_URL`, `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS`, `INFRAHUB_SYNC_BUILD_NETRC_FILE`) is not accepted, the netrc file cannot be read, or the worker cannot read the list of the adapter files of its image. The worker takes the job and ends it at once, so it does not wait until `adapter-build-not-taken`. The log of the worker names the variable, never its value (review fixes of Phase 11; the build network settings added on 2026-12-02, second session). |
| `adapter-build-failed` | Another error of the build. The failure holds the class of the error, not its message. |

A file that the build produced and that a check of [adapter-file.md](./adapter-file.md) refuses gives the
install refusal in `install`, with the state `built`.

## Changes to existing routes

### `POST /api/configs`, `POST /api/configs/{config_id}/versions`, `POST /api/configs/validate`

- A configuration version is validated with the active version of the adapter that its source names. No active
  version gives the finding `missing-adapter` (error), with the adapter name in the message.
- `adapter_version` of `POST /api/configs/{config_id}/versions` is removed, with `422
  config-schedule-version-not-valid` and `409 config-uses-no-adapter-version`.
- `409 config-adapter-changed` when an install, an activation or a start changed the active version between the
  validation and the registration. The caller sends the request again.
- `422 config-uses-another-adapter` is removed: a configuration has no adapter of its own since 2026-11-30, so a
  new configuration version may name another adapter, and is validated at registration (confirmed by the
  product owner, 2026-11-30, second session).
- `source.adapter` or `destination.adapter` gives the finding `adapter-override-not-supported` (error).
- The response of a refused registration carries the findings in `details.findings` (FR-025).
  `POST /api/configs/validate` carries them in the same refusal.
- The configuration resource holds `adapter` (`name`, `version`, `valid`), or null. The configuration version
  resource holds `validated_with`.
- `POST /api/configs/{config_id}/versions/{registry_version}/validate` reports with the active version.

### `GET /api/runs/{run_id}` and the run lists

- The run resource holds `adapter` (`name`, `version`, `sha256`), or null for a run that loaded no source
  adapter.

### Run refusals at start

A run that cannot load its adapter fails its stage before any read, with a failure record whose cause is one of
the codes below. "Repair list" marks the causes that an install or an activation by an administrator repairs
(`ADAPTER_CAUSES_AN_ADAPTER_ACTION_REPAIRS`, renamed from `ADAPTER_CAUSES_A_MOVE_REPAIRS`; decision 2). The
action is an install or an activation.

| Cause code | Repair list | When |
| --- | --- | --- |
| `adapter-override-not-supported` | no | The stored package sets `source.adapter`, whatever adapter its source names. The message says that a new configuration version without it is needed. |
| `adapter-not-installed` | yes | The adapter that the source names has no active version. It replaces `adapter-version-not-recorded`, which named a configuration with no adapter version (FR-033, removed). |
| `adapter-version-not-validated` | no | The configuration version had no recorded validation with the active version, and the validation at run start has an error finding. The failure record carries the code and the location of each finding, and no message. The refusal is per configuration version; the hint names `configs version` and `schedules change`. |
| `adapter-library-version` | yes | The adapter requires a library version that this Sync release does not provide. |
| `adapter-library-provided` | yes | The file carries a library that this Sync release provides itself. |
| `adapter-library-missing` | yes | The adapter requires a library that neither the file nor this Sync release has. |
| `adapter-platform-mismatch` | no | The file does not fit the Python version or the processor type of the worker. |
| `adapter-version-removed` | yes | The file of the version was removed between the read of the active version and the read of the file. |
| `adapter-file-unavailable` | no | The object cannot be read. |
| `adapter-checksum-mismatch` | no | Size or SHA-256 differs from the row, in the object store or in the cache of the worker. A cached file that differs is removed, so the next run reads the object store. |
| `adapter-file-too-large` | no | The recorded size is over the file limit of this deployment, or the file passes the limit on the unpacked size or on the members when the worker unpacks it. |
| `adapter-file-unreadable` | yes | The verified bytes are not a zip archive that follows the rules of [adapter-file.md](./adapter-file.md). |
| `adapter-declaration-unreadable` | yes | The stored declaration of the version cannot be read (FR-030e; decision 3). The name is a choice of this revision. |
| `adapter-sync-version-unsupported` | yes | `sync_versions` does not include the running Sync version. |
| `adapter-unpack-dir-noexec` | no | The file holds compiled code, and the directory that the worker unpacks into is on a mount with the option `noexec` (research R23). The message names `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` (FR-030a). |
| `adapter-unpack-dir-error` | no | A disk error while the worker writes, reads or removes in the unpack directory, for example a full disk (FR-030d; decision 3). The record holds the class of the error. The name is a choice of this revision. |
| `adapter-entry-outside-file` | yes | A class was not loaded from the unpacked file. |
| `adapter-load-failed` | yes | A module that `entry` names raised an error at import, or has no class with the stated name. The failure record holds the class name of the error and no text of it. |
| `adapter-version-changed` | no | An earlier execution of the run recorded another adapter version than the active one now. The next action is a new plan. |

The failure record has the failure type `adapter_unavailable`. Its `reason` holds the cause code, its `adapter`
the name and the version (the version is null for `adapter-not-installed`), and its `findings` the code and the
location of each finding for `adapter-version-not-validated`. For `adapter-load-failed`, `error_type_of_import`
holds the class name of the error. The record holds no content of the file, no member name and no value of a
setting.

A store error, a database error or an internal Sync error during the loading step is not an
`adapter_unavailable` failure. It is an ordinary failure whose record and run log hold the class of the error and
not its message (FR-030f; decision 3).

No run with the failure type `adapter_unavailable` counts toward the failed runs that stop its schedule
(FR-026c). It appears in the run lists with its failure record, as any other run does.

### `GET /api/health`

The check `adapters`, next to `dependencies` and `workers` (FR-034, FR-034a).

Without sign-in:

```json
{"adapters": {"status": "degraded", "versions_that_cannot_run": 1, "newer_maintained_versions": 2, "configurations_not_valid": 3}}
```

With sign-in, the same fields plus:

```json
{
  "adapters": {
    "versions": [{"name": "netbox", "version": "1.4.0", "causes": ["adapter-library-version"], "configurations": 3}],
    "newer_versions": [{"name": "nautobot", "active": "1.0.0", "available": "1.1.0"}]
  }
}
```

- `status` is `ok`, `degraded` or `unknown`. It is `degraded` when a count other than
  `newer_maintained_versions` is above zero. It is `unknown` when the product database could not be read within
  the time limit of a check; the counts are then null and the lists empty.
- `versions` holds each active version that a run would refuse under this Sync release. `causes` holds the cause
  codes `adapter-sync-version-unsupported`, `adapter-library-version`, `adapter-library-provided`,
  `adapter-library-missing`.
- `newer_versions` holds each adapter whose kept version added by a start is ordered after its active version
  (decision E).
- `configurations_not_valid` counts the configurations of FR-034: those listed by the history entry of the active
  version with no later validation with it.
- The check shows no identifier and no name of a configuration, with or without sign-in.
- The check does not change `status` of the report or the status code of the answer. An administrator's install
  or activation repairs what it reports; a restart does not.
- The check reads the product database only. It reads no object and loads no adapter code.

The log lines at start are warnings: one for each item of `versions`, one for each item of `newer_versions`, and
one with the number of configurations that are not valid. A start with nothing to report writes no line.

## Events

Family `adapter`, with the related resource kinds `adapter_version` (identifier `<name>@<version>`) and
`adapter_source` (its name). The kind `adapter_package_index` is removed on 2026-12-02 (second session):

- `adapter.installed` (an install by an administrator or an activation by a start), `adapter.activated` (with the
  account), `adapter.removed` (by an administrator or automatic)
- `adapter.install_refused`, `adapter.activation_refused`, `adapter.removal_refused`, with the code of the refusal
  in `cause`
- `adapter.build_failed`, when a build job ends `failed`, with its cause code
- `adapter.source_created`, `adapter.source_token_changed`, `adapter.source_deleted`, and their refusal
  `adapter.source_refused`, with the code in `cause` (chunk 9 of Phase 11). `adapter.package_index_changed` and
  `adapter.package_index_refused` are no longer written (second session of 2026-12-02)
- `adapter.build_access_released`, when the worker of a build job receives its access values, with the build
  job in `build_job_id` and no value (chunk 9 of Phase 11)

`adapter.registered`, `adapter.registration_refused`, `adapter.moved` and `adapter.move_refused` are no longer
written.

The full type has the prefix `infrahub_sync.`. Details hold `adapter_version`, `sha256`, `from_adapter_version`
(the version that was active before), `source_kind`, `git_commit`, `build_job_id` and `invalid_configurations`.
The event of an install of a prebuilt file under a reserved name with `allow_reserved_name`, and of an activation
of such a version, also holds `reserved_name_override: true`; other events do not hold the key (decision of
2026-12-01). The reason of the administrator is the `reason` of the event. Details hold no value of a setting, no token, no password
and no file content.

### `POST /api/schedules` and `POST /api/schedules/{schedule_id}/change`

- Creating a schedule, or changing the configuration version it names, validates that version with the active
  version of its adapter, and records the validation.
- `422 schedule-version-not-valid-for-adapter`, with `details.findings`, when there is an error finding.
- A change that names no configuration version validates nothing.
- The transaction that writes the schedule locks the row of `adapter_active_versions` and checks again: a recorded
  validation of the pair is enough, otherwise it validates the version there. An install or an activation that
  committed in between is seen, and the request is refused with the same code and its findings. The refusal stores
  nothing and releases its receipt.

### `GET /api/schedules` and `GET /api/schedules/{schedule_id}`

- While the runs of a schedule are refused for their adapter, the schedule resource shows it, with the name of
  the configuration (FR-026c). The fields are `waiting_for_adapter_action` (renamed from
  `waiting_for_adapter_move`) and `refused_for_adapter`: each `null`, or `{run_id, config_id,
  configuration_name, reason, adapter_name, adapter_version}`, where every key after `config_id` can be `null`.
  At most one is set, only while the schedule is active, the `sync_failure` of its latest run has the failure type
  `adapter_unavailable`, and the version that the run could not load is still the active one.
  `waiting_for_adapter_action` holds a refusal whose cause is in the repair list above; `refused_for_adapter`
  holds any other refusal. After an install or an activation, both are `null`. A paused, stopped or deleted schedule
  sets neither.
- A run refused for its adapter neither adds one to the count of failed runs in a row nor sets it to zero.
- An install or an activation does not change the state of a schedule. A stopped schedule stays stopped until the
  administrator starts it again (FR-041a).
