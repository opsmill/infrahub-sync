# Contract: HTTP API

Revised on 2026-12-07 for the Git-only model ([spec.md](../spec.md), sessions of 2026-12-05 and 2026-12-07; records
0067 to 0070). The changes of that day:

- removed: the install of a prebuilt file, the upload of a source archive, the activation, the build jobs, the worker
  route that released the token of an adapter source to a build, reserved names, the automatic removal of kept files,
  and `source_builds` of `GET /api/me` (FR-099);
- the only install route is `POST /api/adapters/install/adapter-source`, and the Sync API fetches the source during
  the request (FR-061, FR-062);
- the read routes and the health check add the commit SHA, worker readiness and pending installs (FR-016, FR-034a,
  FR-095, FR-097);
- `infrahub` and `genericrestapi` are installed adapters and are recorded (FR-022b, FR-023).

The JSON field names that this revision adds are not known unless a source names them. Where this file writes "not
known", the specification does not decide the fact.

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

*Changed on 2026-12-07 (FR-068a, FR-068b): `source_builds` and `INFRAHUB_SYNC_SOURCE_BUILDS` are removed. The
route answers as before this specification:*

```json
{"actor": "admin", "administrator": true, "approval_required": false}
```

*A site that allows no install gives no account the `manage-adapters` permission (FR-017). The text below is
history.*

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

*Changed on 2026-12-07 (FR-016, FR-057, FR-095, FR-097, FR-099).* Each item gives:

- the name of the adapter, `infrahub` and `genericrestapi` included (FR-022b);
- the active version, its checksum of the stored source, and whether it supports this Sync version;
- the account that installed the active version, or `start` for bootstrap and the migration, and the time;
- its source: the adapter source, the address, the tag or commit that the request named, the directory and the
  commit SHA. No item has an origin "from the Sync image", a source archive or a prebuilt file, and no item holds a
  token;
- for each version, the number of sync workers that have it ready (FR-095);
- a pending install or migration, with its cause (FR-097);
- the number of configurations whose source names the adapter.

Removed from the item: `kept_versions` (FR-058), `newer_maintained_version` (FR-034: whether Sync reports that the
list names a newer version than an active version that can run is not known), `reserved_name_override` (FR-020),
and the origin `image`. The JSON field names of the commit SHA, the tag, the SHA-256 of the lock, the readiness count
and the pending install are not known.

*Decided on 2026-12-07 (T267), not confirmed by the product owner:* `pending_install` of a list item and of
`GET /api/adapters/{name}` is `null`, or `{"kind", "version", "tag", "commit", "cause", "recorded_at"}`, where
`kind` is `install` or `migration`. Only an adapter that has a version has an item, so the pending install of an
adapter with no version (the Infrahub adapter of a new deployment) shows in the health check only.

*Decided on 2026-12-07 (T251), not confirmed by the product owner:* `active.ready_workers` of a list item, and
`ready_workers` of each version of `GET /api/adapters/{name}`, are the number of sync workers whose row of
`adapter_worker_readiness` is younger than 180 seconds and holds the version with its checksum. The example below is the shape before 2026-12-07, kept as history.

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

Rules before 2026-12-07, kept as history:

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

*Changed on 2026-12-07 (FR-016, FR-058, FR-096): `versions` lists every version that Sync has known, whether its
stored source is still present or was removed by the expiry task. No version is "kept" for an activation. The
field that says whether the stored source is present is not known.*

The item above, plus `versions` (each kept and removed version, in the shape of the next route without
`declaration`) and `configurations_not_valid`: each configuration listed by the history entry that made the
active version active and that has no later validation with it, as `{config_id, name, registry_version}`.
`404 adapter-not-found` when the adapter has no version.

### `GET /api/adapters/{name}/versions/{version}`

In the routes that name `{version}`, the Sync API reads the version in its normal form. A text that is not a
version, such as one with a control character, is answered `404 adapter-version-not-found` before any receipt,
audit event or log line, so the text is never recorded.

*Changed on 2026-12-07 (FR-013, FR-091, records 0067 and 0068):*

- *`size_bytes`, `python_tag` and `platform` are removed: there is no adapter file.*
- *`kept` and `state = registered` no longer mean "the file is kept". The field that says whether the stored source
  is present is not known.*
- *The version adds the checksum of the stored source, the SHA-256 of the lock, the adapter source, the address,
  the tag or commit, the directory, the commit SHA, the actor (an account or `start`) and the time (FR-013).
  Decided on 2026-12-07 (T227) by the implementer, not confirmed by the product owner: `sha256` is the checksum of
  the stored source, and the other fields are `lock_sha256`, `adapter_source`, `address`, `reference`, `directory`
  and `commit`, the keys of the `source` of a history entry, next to `registered_by` and `registered_at`. T237 adds
  them. `size_bytes`, `python_tag` and `platform` left the answer with T233.*
- *`declaration` is the declaration read from the directory of the adapter (FR-007).*
- *The number of sync workers that have the version ready is added (FR-095); its field name is not known.*
- *`origin` is no longer `image`. Its new values are not known.*

The example below is the shape before 2026-12-07, kept as history.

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

*Changed on 2026-12-07 (FR-057, record 0068):*

- *An entry records each install: by an account, by bootstrap and by the migration. `actor` is the account, or
  `start` for bootstrap and the migration.*
- *Each entry gives the version, the time, the reason, the adapter source and its address, the tag or commit that
  the request named, the directory, the commit SHA and the checksum.*
- *The `activate` action is removed. Whether `start` stays a value of `action`, beside the actor `start`, is not
  known.*
- *The source kinds `archive`, `file` and `image` are removed (FR-057, FR-060). Whether `source.kind` stays, with
  `adapter-source` as its one value, is not known.*
- *`build_job_id` and `reserved_name_override` are removed (FR-099, FR-020).*
- *`file_kept` is replaced by a field that says whether the stored source of the version is present; its name is not
  known. The entry stays after the expiry task removes the stored source (FR-057, FR-096).*

*Changed on 2026-12-08 by the product owner:* the reason is optional. `reason` is `null` for an entry whose request
gave no reason.

The example and the rules below are the shape before 2026-12-07, kept as history.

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

### `GET /api/adapter-builds/{build_job_id}` (removed)

*Removed on 2026-12-07 (FR-062, FR-074, FR-099, record 0067): there is no build job. The install answers in its
request. The text below is history.*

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
credential routes do. A `reason` is required for an install: 1 to 512 characters, printable and trimmed. A reason
that holds a secret of the process or the prefix of a token answers `422 secret-parameter-refused`. *Changed on
2026-12-07: the activation is removed (FR-056). Whether the removal of a version by an administrator stays, with its
reason, is not known (FR-042).*

*Changed on 2026-12-08 by the product owner:* the reason is optional, for an install, a check and a removal. A
missing reason is recorded as `null`, never as a default text. A reason that is given keeps its rules: 1 to 512
characters, printable and trimmed, and no secret of the process or token prefix.

### The answer of an install

*Changed on 2026-12-07 (FR-014, FR-053, FR-055, FR-062): the activation is removed, so this is the answer of an
install only. The Sync API answers it in the install request (FR-062).*

- *`adapter.sha256` is the checksum of the stored source (FR-013). The answer adds the commit SHA and the SHA-256
  of the lock; their field names are not known.*
- *`reserved_name_override` is removed (FR-020).*
- *Whether `check` stays is not known (FR-055). When it stays: `history_id` is null, no active version changes, and
  no version, stored source or history entry is stored. Whether a check fetches the whole source and runs every
  check of FR-015 is not known. The rules on a check of a source archive and on the job of a check are removed
  (FR-060, FR-062).*
- *`libraries_checked` is kept in the example as history. Whether it stays is not known.*

The example below is the shape before 2026-12-07, with the rules that still apply after it.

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

### `POST /api/adapters/install/file` (removed)

*Removed on 2026-12-07 (FR-063, FR-099, record 0067): there is no adapter file, and `allow_reserved_name` goes with
the reserved names (FR-020). A request to this path answers `404`, as any unknown path does. The text below is
history; the rule on `200` and `201` for a known name and version is replaced in
`POST /api/adapters/install/adapter-source`.*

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

### `POST /api/adapters/install/source` (removed)

*Removed on 2026-12-07 (FR-060, FR-099, record 0067): the upload of a source archive is removed, so that every
installed version has a commit SHA and a repository address. A request to this path answers `404`. The text below is
history.*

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

Installs from an adapter source (FR-061). *Changed on 2026-12-07: this is the only install route (FR-061, FR-099).
The Sync API fetches the source during the request and answers with the result of the install; there is no build
job (FR-062, record 0067).*

The route after 2026-12-07:

- The body names an adapter source, a tag or a full commit, and a directory of the repository, with the reason. The
  directory is required (FR-061). *Changed on 2026-12-08 by the product owner:* the reason is optional; it can be
  absent or `null`. The request carries no token and no address. *Decided on 2026-12-07 (T231), not
  confirmed by the product owner:* `check` stays; it fetches the source, runs every check of FR-015 and stores
  nothing (FR-055).
- The Sync API reads the repository with `git` (FR-079) at the address stored with the adapter source, with its
  token when one is set. The token never leaves the Sync API: it is used only in the `git` processes of this fetch,
  and only for the address stored with it (FR-069). Each `git` process gets the environment of FR-073 and FR-073a.
- The Sync API checks the source as data, with no code of the project or of a library run (FR-008, FR-064), and
  refuses the install, names the cause and makes no version active when (FR-015):
    - the declaration is missing, cannot be read, or has a format version that this Sync release does not read;
    - the running Sync is outside the `sync_versions` range of the declaration;
    - a library that the adapter carries requires a library that Sync provides, at a version that the running Sync
      does not satisfy;
    - the adapter carries a library that Sync provides;
    - the project has no `uv.lock`;
    - the lock takes a library from a local path, a directory, Git or a URL: `adapter-source-local-path`, which names
      the dependency, before anything is stored (FR-075). A workspace member is accepted under the rule of
      [`brief-adapters-workspace.md`](../brief-adapters-workspace.md);
    - the stored source would be larger than the size limit (FR-091);
    - the source contains a module with the name of a module that Sync or a provided library has;
    - the package of the adapter holds compiled code (FR-067);
    - an adapter that is not the Infrahub adapter states the role `destination` (FR-011).
- The install reads the metadata of each locked wheel from the package index for `linux/amd64` and `linux/arm64`
  (research R33, T235, `infrahub_sync/adapter_files/wheel_metadata.py`). It refuses the install, and stores nothing,
  with `adapter-library-no-wheel` when a locked file is missing for a processor type, `adapter-library-no-hash`,
  `adapter-library-hash-mismatch`, `adapter-package-index-unavailable`, or `adapter-library-metadata-unreadable`
  (new on 2026-12-07, T235: no existing code names a metadata file that cannot be read) (FR-015). *Decided on 2026-12-07 (T225), not confirmed by the product owner:* the size limit of a stored source is
  `INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES`, 16 MiB by default, with the cause code `adapter-source-too-large`, as for
  the source archive of the alpha; it applies to the bytes of the stored source (FR-091). How Sync recognises
  the Infrahub adapter, by its name or by its address and directory, is not known (FR-011).
- The cause codes of the other refusals, and of a repository, tag, commit or directory that cannot be read, are not
  known for this route. Before 2026-12-07 they were build job causes (see "Build job causes (removed)").
- A name and version keeps one checksum (FR-014):
    - an install of a new name and version stores it and makes it active;
    - an install of a known name and version with the same checksum makes it the active version again, and stores
      its source again when the expiry task removed it;
    - an install of a known name and version with another checksum is refused with `409 adapter-version-exists`.
- The status codes of a successful install are not known. The answer is "The answer of an install".
- The Sync API writes the stored source, the version row, the history entry, the change of the active version, the
  validation rows, the warning and the audit event in one transaction (FR-091, FR-062). No object is written to S3.
  The transaction sends a PostgreSQL notification, so that each sync worker pre-heats the version (FR-094).
- The install validates and warns as FR-052 and FR-053 state, and does not start a stopped schedule (FR-041a).
- A refusal writes the event `adapter.install_refused`, with the code in `cause` (FR-021).
- *Recorded on 2026-12-07 (chunk 6, T237):* the route answers `201` with the answer of an install when the active
  version changed, and `200` when the version was active already and for `check`. A refusal of a check of FR-015,
  FR-075 or FR-101 answers `422` with its code; a repository or a package index that does not answer gives `502`
  with `adapter-git-unavailable` or `adapter-package-index-unavailable`. A repository read with no tag of that name
  or a directory that the commit does not hold gives `422` with `adapter-git-reference-not-found` or
  `adapter-source-directory-not-found`. With `check`, `libraries_checked` is `true`, because the check reads the
  metadata of each locked wheel, and `adapter.sha256` is null. The fetch of one install has a time limit of 600
  seconds, the default of the build job of the alpha; no setting changes it.

The example and the rules below are the route before 2026-12-07. The rules on the job, the worker, the release of the
token, reserved names and prebuilt-only mode are removed; they stay as history.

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

### `POST /api/adapters/{name}/activate` (removed)

*Removed on 2026-12-07 (FR-056, record 0068): the active version is the version installed most recently. An
administrator goes back to an earlier version by installing its tag. `adapter.activated` and
`adapter.activation_refused` are no longer written. The text below is history.*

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

*Changed on 2026-12-08 by the product owner:* the route stays. *Decided on 2026-12-07 (T261) by the advisor:* it was
removed, with its refusal of the active version and `adapter.removal_refused`; chunk 10 removed them in
`37338b2d8`, and they are restored.

Removes any version that is not the active version (FR-042), for a holder of `manage-adapters` (administrators).

- Query: `reason`, optional. A DELETE request carries it in the query, as the deletion of an account does.
  *Changed on 2026-12-08 by the product owner:* the reason is optional. A request without one is removed with no
  reason in the event.
- Headers: `Idempotency-Key`. A refusal releases the receipt, so the same key can be sent again.
- `200` with the version, `"state": "removed"`.
- `409 adapter-version-active` when the version is active. The message names `adapters install` (FR-043).
- `404 adapter-version-not-found`. `403 forbidden` for an account that is not an administrator.
  `422 secret-parameter-refused` for a reason that holds a secret of the process.
- In one transaction that locks the adapter name, the row of `adapter_active_versions` and the row of the version,
  the removal checks that the version is not active, deletes the row of `adapter_version_sources`, sets
  `state = removed`, `removed_by` (the account) and `removed_at`, and writes `adapter.removed` with the account and
  the reason, as the expiry task does for `sync:expiry`. The version row, the history entries and the run records
  stay (FR-044).
- A saved plan that is not applied (a run in phase `planned`), or a run that is not finished, does not refuse the
  removal. A later verify, apply or resume of a plan whose recorded adapter version (`run_adapter_uses`) is removed
  is refused with `409 adapter-version-removed`, before any receipt is reserved, and the message says to create and
  review a new plan with `infrahub-sync plan`. The refusal is recorded in the audit history of the run with the
  outcome `refused-adapter-version-removed`. A version that the expiry task removed (`removed_by = sync:expiry`)
  does not refuse the plan: the expiry task keeps the version of each run that can still be verified, applied or
  resumed, and its behavior does not change.
- A stage that runs at that moment keeps its lease and its installed directory, and finishes. A worker removes the
  directory later, as for any inactive version (FR-030c).
- Removing a removed version, by an account or by the expiry task, returns `200` and changes nothing: no event is
  written.
- Each refusal writes `adapter.removal_refused` with its code in `cause`.
- An install of the same name, version and checksum stores the source again and returns the version to
  `registered` (FR-014).

### Removal of a stored source by the expiry task

*Changed on 2026-12-07 (FR-058 removed, FR-096, record 0068): the rule of five kept files is removed.*

- The expiry task (`sync:expiry`) removes the stored source of a version when the version is not active and no
  unfinished run uses it, including a run whose saved plan recorded that version of the Infrahub adapter (FR-093,
  record 0069).
- Version rows and history rows are kept. A finished run keeps its record of the version, the commit and the SHA-256
  of the lock (FR-044, FR-096).
- The removal is written to the audit record with the actor, the adapter name, the version and the checksum
  (FR-021). The name of its event is not known.
- How often the expiry task runs is not known.

*Decided on 2026-12-07 (T262) by the advisor, not confirmed by the product owner:* no new loop; the trigger of
`sync:expiry` that existed before and its event `adapter.removed` are kept. *Recorded on 2026-12-07 (chunk 10):*

- The expiry task runs in the transaction of each install that makes a version active, for the adapter of that
  install, after the active version is written. An install of the version that is active already, and a check,
  remove nothing. No other trigger exists: the source of a version whose last unfinished run ends after an install
  stays until the next install of that adapter that makes a version active.
- A run is unfinished while it has no `finished_at` or an execution that has not ended, while its saved plan can
  still be applied (phase `planned`), and while its interrupted write can still be resumed
  (`reconciliation_required` in any phase but `cancelled`, as `runs resume` reads it). An interrupted plan is
  planned again, never resumed, so it keeps nothing. A run uses a version when `run_adapter_uses` names it, for any
  role.
- For each other `registered` version of the adapter, the expiry task deletes its row of `adapter_version_sources`
  and sets the version row to `removed` with `removed_by = sync:expiry` and `removed_at`: `state` says whether the
  stored source is present (T261). An install of the same name, version and checksum stores the source again and
  sets the row back to `registered` (FR-014).
- Each removal writes `adapter.removed` with the actor `sync:expiry`, the operation `adapter-install`, the adapter
  version and the checksum, and no reason. The reason `kept-versions-limit` of the earlier rule is not written.
- `kept`, `state` and `file_kept` of the resources show whether the stored source is present: no new field.

The rule before 2026-12-07, kept as history:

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
- *Changed on 2026-12-07 (FR-031, FR-087): the OpsMill repository is `https://github.com/opsmill/infrahub-sync-adapters`.
  On a new deployment, bootstrap registers it as an adapter source with no action of an administrator. The name that
  bootstrap gives it, and the actor of its event, are not known.*

### `POST /api/adapter-sources/{name}/token`

Changes the token. Body: `{"token": "…"}`, or `{"token": null}` to remove it. `200` with the item.
`422 adapter-source-token-invalid` for a token that holds a character that is not printable. Writes
`adapter.source_token_changed`. The address does not change: to change it, delete the adapter source and create
another.

### `DELETE /api/adapter-sources/{name}`

`204`, and the event `adapter.source_deleted`. `409 adapter-source-in-use` while a build job of it is `waiting`
or `building` (FR-072).

*Changed on 2026-12-07 (FR-072): there is no build job, so that refusal is removed. Whether a deletion is refused
while an active version or the list of maintained adapters (FR-032a) names the adapter source, and with which code,
is not known. History entries keep their copy of the name and the address.*

*Decided on 2026-12-07 (T270), not confirmed by the product owner:* the deletion is not refused, also while an
active version was installed from the adapter source, and `409 adapter-source-in-use` is removed. An active version
runs from its stored source, and its row and its history keep the name and the address, so the adapter list and the
adapter page still show them. An install locks the adapter source again in the transaction that stores the version:
when the adapter source was deleted during the fetch, or created again with another address, the install answers
`404 adapter-source-not-found`, writes `adapter.install_refused`, and stores nothing.

## The package index setting (removed)

Removed on 2026-12-02 (second session of [spec.md](../spec.md), FR-068): `GET` and `PUT /api/adapter-package-index`,
`POST` and `DELETE /api/adapter-package-index/additional-indexes`, their codes `adapter-package-index-invalid`,
`adapter-package-index-exists` and `adapter-package-index-not-found`, and their events. A request to one of these
paths answers `404`, as any unknown path does. The deployment sets the package indexes of a build in the
environment of each worker: `INFRAHUB_SYNC_BUILD_INDEX_URL`, `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` and
`INFRAHUB_SYNC_BUILD_NETRC_FILE` (contracts/cli.md, "Environment of the deployment").

*Changed on 2026-12-07 (FR-068): the build worker and its settings are removed. Each sync worker and the Sync API read
the same package index settings from their environment: `INFRAHUB_SYNC_RUNTIME_INDEX_URL`, the additional indexes,
the optional netrc file and the proxy variables. The names of the settings of the additional indexes and of the netrc
file are not known. No route of the Sync API reads or changes them.*

## Worker routes

*Changed on 2026-12-07: the worker route of a build job is removed. This revision adds no worker route. A worker
records the versions that it has ready and its last pre-heat error (FR-095) in the product store directly, in
`adapter_worker_readiness` (T251), as it reads the active versions there.*

### `POST /api/worker/adapter-builds/{build_job_id}/credentials` (removed)

*Removed on 2026-12-07 (FR-069, FR-099, record 0067): the token of an adapter source never leaves the Sync API, and
there is no build job. `adapter.build_access_released` is no longer written. The text below is history.*

Releases the access values of one build job to the `worker` account (FR-069), as
`POST /api/worker/runs/{run_id}/credentials` releases those of a run.

- Releases only the token of the adapter source that the job names, with the address stored with it; the worker
  sends it to no other address. *Changed on 2026-12-02 (second session): the user names and passwords of the
  indexes are no longer released; the worker reads them from its netrc file (FR-068).*
- The worker asks for every job, also a job of a source archive, whose answer holds no value, so that
  prebuilt-only mode can stop it (FR-068a, FR-069).
- `422 adapter-source-builds-disabled` in prebuilt-only mode, for every job, a check included. The worker ends the
  job `failed` with that cause before any download.
- Spec 032 adds the `X-Sync-Claim-Proof` header. The worker generates a fresh secret when it takes the
  job and supplies the same secret when it retries release. The API checks its verifier, the active job,
  its deadline and the recorded worker identity before releasing any value. Missing, invalid and expired
  proofs return `403 claim-proof-refused`. A job claimed before the upgrade must be resubmitted.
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

### The build job of the worker (removed)

*Removed on 2026-12-07 (FR-068c, FR-099, record 0067): the build worker, its work pool and the `build` role are
removed. The text below is history.*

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

### Build job causes (removed)

*Removed on 2026-12-07 (FR-062, FR-074, FR-099): there is no build job. Some of these causes describe a refusal that
the install of FR-015 or FR-075 still makes, or a failure of the `git` read of the Sync API or of the `uv` install on a
worker. Which of these codes the new install, the pre-heat and a run use is not known, except
`adapter-source-local-path` (FR-075). `adapter-name-reserved`, `adapter-source-builds-disabled` and every
`adapter-build-*` code are removed with the reserved names, prebuilt-only mode and the build (FR-020, FR-068a,
FR-099). The table below is history.*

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
- `409 config-adapter-changed` when an install changed the active version between the validation and the
  registration: an install by an account, by bootstrap or by the migration. The caller sends the request again.
  *Changed on 2026-12-07: the activation is removed (FR-056).*
- *Changed on 2026-12-07 (FR-022b): a source that names `infrahub` or `genericrestapi` is validated with the active
  version of that installed adapter and recorded, as any other adapter is.*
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
- *Changed on 2026-12-07 (FR-023, FR-093): the run records, for each installed adapter that it loaded, the Infrahub
  adapter included, the adapter name, the version, the commit SHA and the SHA-256 of the lock, and `runs show`
  displays them. A plan also records the version of the Infrahub adapter that verify, apply and resume load. The JSON
  field names, whether `sha256` stays, and the shape that holds more than one adapter are not known.*
- *Recorded on 2026-12-07 (chunk 6, T245):* `adapter` of the run resource holds `name`, `version`, `sha256` (the
  checksum of the stored source), `commit` and `lock_sha256`; the last two are null for a run recorded before
  them. `runs show` prints them on its `adapter:` line. The shape for more than one adapter is not known.

### Run refusals at start

A run that cannot load its adapter fails its stage before any read, with a failure record whose cause is one of
the codes below. "Repair list" marks the causes that an install or an activation by an administrator repairs
(`ADAPTER_CAUSES_AN_ADAPTER_ACTION_REPAIRS`, renamed from `ADAPTER_CAUSES_A_MOVE_REPAIRS`; decision 2). The
action is an install or an activation.

*Changed on 2026-12-07 (FR-026, FR-026c, FR-027, FR-030, FR-030a to FR-030d, FR-093):*

- *The repair list names the causes that an install repairs; the activation is removed.*
- *A plan or sync loads the active version of its source adapter and of the Infrahub adapter. Verify, apply and
  resume load the Infrahub adapter version that the plan recorded (FR-093).*
- *Before any read, the run checks the three cases of FR-015 (`adapter-sync-version-unsupported`,
  `adapter-library-version`, `adapter-library-provided`), computes the digest of the installed directory and compares
  it with the manifest that the worker wrote (FR-027, FR-030c). A run whose version is not installed on its worker
  installs it from the stored source and the package index (FR-030). *Decided on 2026-12-07 (T230), not confirmed by
  the product owner:* a directory that differs from its manifest is installed again only when no other stage leases
  it; otherwise the run is refused with `adapter-checksum-mismatch` (FR-030c).*
- *When the Infrahub adapter version that the plan recorded cannot run under the current Sync, apply is refused, and
  the message says that a new plan is needed (FR-093). Its cause code is not known.*
- *Until bootstrap or the migration installs the listed version, a run that needs the adapter is refused with the
  cause of the pending install (FR-031, FR-097). Its cause code is not known.* *Decided on 2026-12-07 (T267), not
  confirmed by the product owner:* no new code. A run whose adapter has no active version keeps
  `adapter-not-installed` (the decision named `missing-adapter`, which is the finding of a registration, not the
  cause of a run), and its failure adds `pending_install: {"cause": ...}` and names the pending install in its text.
  A run whose active version cannot run keeps the cause of that version.
- *These causes describe the adapter file and are removed with it: `adapter-platform-mismatch`,
  `adapter-file-unavailable`, `adapter-file-too-large`, `adapter-file-unreadable`, `adapter-entry-outside-file`
  (FR-099).*
- *Decided on 2026-12-07 (T230), not confirmed by the product owner: `adapter-checksum-mismatch` stays, for an
  installed directory that differs from its manifest (FR-030c). `adapter-version-removed` stays, for a version whose
  stored source the expiry task removed (FR-096).*
- *`adapter-unpack-dir-noexec` and `adapter-unpack-dir-error` stay, for the volume of installed versions (FR-030a,
  FR-030d). Whether the setting that the message names keeps the name `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` is not
  known.*
- *A failure of the install by a run reuses the codes of the download step
  (`infrahub_sync/adapter_files/worker_download.py`): `adapter-package-index-unavailable` for a package index that
  cannot be reached or refuses the user name and password, `adapter-library-hash-mismatch` for a wheel whose hash
  differs from the lock, and `adapter-library-no-wheel` for a lock that records no wheel for the processor type of
  the worker (FR-065). Decided on 2026-12-07 (T230), not confirmed by the product owner.*
- *Recorded on 2026-12-07 (chunk 6, T243):* the three codes of the download step are cause codes of a run
  (`AdapterLoadCause`) with their own texts in the failure record. None is in the repair list. A stored source whose
  SHA-256 is not the checksum of the version is refused with `adapter-checksum-mismatch`, before the install.

The table below is the table before 2026-12-07; the notes above change it.

| Cause code | Repair list | When |
| --- | --- | --- |
| `adapter-override-not-supported` | no | The stored package sets `source.adapter`, whatever adapter its source names. The message says that a new configuration version without it is needed. |
| `adapter-not-installed` | yes | The adapter that the source names has no active version. It replaces `adapter-version-not-recorded`, which named a configuration with no adapter version (FR-033, removed). |
| `adapter-version-not-validated` | no | The configuration version had no recorded validation with the active version, and the validation at run start has an error finding. The failure record carries the code and the location of each finding, and no message. The refusal is per configuration version; the hint names `configs version` and `schedules change`. |
| `adapter-library-version` | yes | The adapter requires a library version that this Sync release does not provide. |
| `adapter-library-provided` | yes | The file carries a library that this Sync release provides itself. |
| `adapter-library-missing` | yes | The adapter requires a library that neither the file nor this Sync release has. |
| `adapter-platform-mismatch` | no | The file does not fit the Python version or the processor type of the worker. |
| `adapter-version-removed` | yes | The expiry task removed the stored source of the version between the read of the active version and the install by the run (FR-096; T230). *Before 2026-12-07: the file of the version was removed between the read of the active version and the read of the file.* |
| `adapter-file-unavailable` | no | The object cannot be read. |
| `adapter-checksum-mismatch` | no | The installed directory differs from its manifest, and another stage leases it, so the worker cannot install it again (FR-030c; T230). *Before 2026-12-07: size or SHA-256 differed from the row, in the object store or in the cache of the worker.* |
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

*Changed on 2026-12-07 (FR-034, FR-034a, FR-095, FR-097):*

- *The check reports each active version that cannot run under this Sync release, with the number of configurations
  whose source names the adapter; each pending install or migration, with its cause; and the configurations that are
  not valid with the active version of their adapter.*
- *It adds the number of workers that have each version ready, and the last pre-heat error of each worker.*
- *`newer_maintained_versions` and `newer_versions` are removed with the versions that a start added. Whether Sync
  reports that the list of maintained adapters names a newer version than an active version that can run is not
  known (FR-034).*
- *Without sign-in the check shows only the status and the counts. With sign-in it adds the adapter names, the
  versions and the cause codes. It never shows the identifier or the name of a configuration.*
- *An install repairs what the check reports; the activation is removed. The Sync API tries a pending install again
  at an interval that is not known, and an administrator can start the install of the listed version by a route
  that is not known (FR-097).*
- *Decided on 2026-12-07 (T267), not confirmed by the product owner:* `pending_installs`, the number of pending
  installs, is in every answer; with sign-in, `pending` gives one item for each, `{"name", "kind", "version",
  "cause", "recorded_at"}`. A pending install makes the check `degraded`. No route or flag starts the install of the
  listed version: an administrator runs the ordinary `adapters install`, whose transaction ends the pending install.
  Decision of T269: the check reports no newer listed version.
- *The JSON field names of the pending installs are not known (T267). Decided on 2026-12-07 (T251), not confirmed by
  the product owner, for the readiness:*
    - *`workers_reporting`: the number of sync workers whose row of `adapter_worker_readiness` is younger than 180
      seconds; `workers_with_preheat_error`: how many of them have a last pre-heat error. Both are in every answer.*
    - *With sign-in, `ready`: one item for each active version, `{"name", "version", "workers"}`, where `workers` is
      the number of those sync workers that have it ready; and `preheat_errors`: one item for each sync worker with a
      last pre-heat error, `{"worker", "adapter", "version", "code", "recorded_at"}`, where `worker` is the host name
      of the worker and `code` is a cause code or the class name of the error, never its text.*
    - *A pre-heat error makes the check `degraded`.*

The examples and rules below are the check before 2026-12-07.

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

*Changed on 2026-12-07 (FR-021, FR-099):*

- *`adapter.installed` records each install: by an account, by bootstrap and by the migration, with the actor `start`
  for bootstrap and the migration. Whether the refusal of an install by bootstrap or by the migration uses
  `adapter.install_refused` is not known.*
- *`adapter.activated` and `adapter.activation_refused` are no longer written (FR-056).*
- *`adapter.build_failed` and `adapter.build_access_released` are no longer written (FR-099).*
- *The removal of a stored source by the expiry task is written to the audit record with the actor, the adapter name,
  the version and the checksum (FR-021). Its event name is not known. `adapter.removed` with the reason
  `kept-versions-limit` is no longer written (FR-058).*
- *Changed on 2026-12-08 by the product owner:* `adapter.removed` by an administrator, with the account and the
  reason, and `adapter.removal_refused`, with the code in `cause`, stay (FR-042, FR-043).
- *The detail keys `build_job_id` and `reserved_name_override` are removed, and `source_kind` no longer takes the
  values `archive`, `file` or `image`. `git_commit` stays. Whether the details add the tag, the directory or the
  SHA-256 of the lock is not known.*

The list below is the list before 2026-12-07.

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
- *Changed on 2026-12-07 (FR-026b, FR-056): the activation is removed. An install by an account, by bootstrap or by
  the migration that committed in between is seen.*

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
- *Changed on 2026-12-07 (FR-026c, FR-041a): the activation is removed. `waiting_for_adapter_action` says that the
  schedule waits for an install, and both fields are `null` after an install. An install by an account or by the
  migration does not start a stopped schedule.*
