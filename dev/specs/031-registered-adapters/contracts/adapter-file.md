# Contract: the adapter file and its declaration

Revised on 2026-12-07 for the Git-only model ([spec.md](../spec.md), sessions of 2026-12-05 and 2026-12-07; records
0067 to 0070). The adapter file is removed; the declaration format and `provided_libraries.json` stay. The stored
source of a version and the installed directory on a worker replace the file. The list of maintained adapters is in
[maintained-adapters-list.md](./maintained-adapters-list.md). A section marked "(removed)" keeps its earlier text as
history.

Revised on 2026-11-30 ([spec.md](../spec.md), the two sessions of 2026-11-30): the signature and
`adapters/release-lock.json` are removed (decision F); the names of the adapters that the image carries are
reserved (FR-020); the source archive and the build of a worker are added (decisions C and D, answers 1 and 6 of
the second session); the start installs or adds the files of the image by the rule of decision E; the generic REST
API adapter is part of the Sync package (FR-076).

## The archive (removed)

*Removed on 2026-12-07 (FR-063, FR-067b, FR-099, record 0067): no zip archive is built, stored in S3 or attached to a
release. The stored source and the installed directory replace it (see the next two sections).*

- One zip archive. Members are regular files only. No encryption, no duplicate names, no names that
  differ only in case, no absolute path and no `..` component.
- A member is stored or compressed with deflate. Another compression method is refused.
- A directory entry with no content is accepted and is not a member. A symbolic link, a device and a
  named pipe are refused. A name that is both a file and a directory of another member is refused.
- A name with a backslash, a colon, a control character, or an empty or `.` component is refused. A
  name longer than 1024 bytes, or with a component longer than 255 bytes, in UTF-8, is refused: a
  worker cannot unpack it on a common Linux file system.
- Sync checks the directory of the archive before it reads a member. It does not trust the sizes that
  the directory declares: it enforces the unpacked limit again on the bytes that it reads and writes.
- At most 64 MiB as a file, and at most 256 MiB and 40,000 members unpacked. Both limits are deployment
  settings; these are the defaults.
- The root holds:
    - `infrahub-sync-adapter.json`
    - the adapter's package, and the `*.dist-info` directory of the adapter project. The adapter project
      is a carried library like any other: its `RECORD` lists the files of the adapter's package, and
      its requirements are checked.
    - each carried third-party library with its `*.dist-info` directory
- Every member is the declaration, a file of the adapter's package, or a file listed in the `RECORD` of a
  carried library. A `.pth` file, `sitecustomize.py` and `usercustomize.py` are refused wherever they are.
  Byte code is refused wherever it is: a `*.pyc` or `*.pyo` file, and any member below a `__pycache__`
  directory. Python imports byte code in place of the source, and nothing checks the one against the other.
- Each `RECORD` line that states a `sha256=` hash for a member of the archive states the SHA-256 of that
  member. A worker compares an unpacked copy with these hashes (research R24), so a line that differs
  would let other content pass that comparison. A line with another algorithm, or for a path that the
  archive does not hold, is not checked; a worker hashes that member from the archive.
- Members are written in sorted order with a fixed timestamp, so that two builds of the same inputs
  differ as little as the installer allows.
- The build command leaves out what the installer adds and a run does not read: `INSTALLER`, `REQUESTED`,
  `direct_url.json`, `uv_*.json`, the directory `bin/` and byte code. It writes each `RECORD` again for
  the files that stay.

## The stored source of an adapter version

New on 2026-12-07 (FR-013, FR-062, FR-091, record 0067). The Sync API fetches the source from Git during the install
request, once for each version, checks it, and stores it in PostgreSQL. The source has one row for each version,
written in the same transaction as the version row and the history entry. The row holds:

- the adapter directory, the directory of the repository that the install request names (FR-061);
- each other directory of the same repository that the lock of the adapter takes as a `directory` source and that
  the adapter reaches, directly or through another such directory: its `pyproject.toml`, its
  `infrahub-sync-adapter.json` and the package that `entry` of that declaration names, keyed by its path from the
  adapter directory, for example `../genericrestapi/pyproject.toml`.

*Changed on 2026-12-09 ([record 0073](../../../adr/0073-an-adapter-lock-may-take-another-directory-of-the-same-repository.md)):
the source holds no root `pyproject.toml`, no root `uv.lock` and no uv workspace member. A uv workspace member is
locked as an `editable` source, which is refused. The SHA-256 of the stored source covers the files of each
directory, so a change to one of them needs a new version of the adapter. Its own `uv.lock` is not read: the lock
of the adapter records every directory.*

Rules:

- The row holds no wheel. No adapter object is written to S3.
- Sync records the SHA-256 of the stored source, and the SHA-256 of the lock (FR-013).
- A size limit refuses an install whose source is too large (FR-015, FR-091). The name and the default of the limit
  are not known. The refusal code is not known.
- The expiry task (`sync:expiry`) removes the stored source when the version is not active and no unfinished run
  uses it (FR-096). An install of the same name and version with the same checksum stores the source again
  (FR-014).
- Which files of the adapter directory the fetch reads, and the format of the row, are not known. The table and
  column names are in [data-model.md](../data-model.md).

## The installed directory on a worker

New on 2026-12-07 (FR-030, FR-030a, FR-030c, FR-065, FR-067, record 0070). A sync worker, and the Sync API for the
Infrahub adapter (FR-092), installs a version into a directory of its own:

- The worker builds the directory in a scratch location from verified inputs: the stored source, checked against
  its SHA-256 in PostgreSQL, and each wheel that the lock records for the platform of the worker, checked by
  `uv --require-hashes` against the lock, from the package index of the sync workers (FR-068).
- The code of the adapter and of the workspace members it uses is copied as files. The build backend that
  `pyproject.toml` names does not run (FR-064, FR-067).
- The worker computes the digest of the directory, writes it to a manifest next to the directory, and publishes
  both by atomic rename.
- Before the import, each run computes the digest of the directory again and compares it with the manifest. A run
  that finds a difference does not import the directory. What it does next is not known.
- The directories and the `uv` cache are on one disk volume that allows the execution of compiled libraries
  (FR-030a).

The digest algorithm and the format and the file name of the manifest are not known.

## `infrahub-sync-adapter.json`, format version 1

*Changed on 2026-12-07 (FR-007, FR-011): the declaration is a file of the adapter directory, not a member of an
adapter file. Sync reads it as data and runs no code (FR-008). The format version stays 1 in the sources; whether
the rows below that name the file change is not known.*

```json
{
  "format_version": 1,
  "name": "netbox",
  "version": "1.5.0",
  "sync_versions": ">=3.0.0a6,<4",
  "python_tag": "py3",
  "platform": "any",
  "roles": ["source"],
  "allowed_settings": ["url", "token", "verify_ssl"],
  "credential_setting_paths": ["token"],
  "credential_fields": {
    "fixed": {"token": "token"},
    "by_setting": null
  },
  "incremental_extraction": true,
  "rules": [],
  "entry": {
    "adapter": "infrahub_sync_netbox.adapter:NetboxAdapter",
    "model": "infrahub_sync_netbox.adapter:NetboxModel"
  },
  "request_error_modules": ["pynetbox."]
}
```

The values above are an example of the shape. The real values for each maintained adapter are in the
`infrahub-sync-adapter.json` file of its project in `opsmill/infrahub-sync-adapters` (FR-001, FR-007). Until
2026-12-07 the projects were under `adapters/` of this repository, for example
`adapters/netbox/infrahub-sync-adapter.json`. Until spec 031 the values were in four tables of the Sync package,
which are removed.

Points of the table below that the model of 2026-12-07 changes:

- `name`: the name `infrahub` is no longer refused. The Infrahub adapter and `genericrestapi` are installed adapters
  (FR-002, FR-022b, FR-076), and reserved names are removed (FR-020).
- `python_tag` and `platform`: they described the carried libraries of an adapter file. A version row no longer
  holds them (see [data-model.md](../data-model.md)). Whether format 1 still states them is not known.
- `roles`: the Infrahub adapter states the role `destination`; every other adapter states the role `source` only,
  and Sync refuses another adapter that states `destination` (FR-011).
- `entry`: the rule "inside the file" applied to an adapter file. The rule for an installed directory is not known.

| Field | Rule |
| --- | --- |
| `format_version` | Integer. This release reads 1. Another value is refused. |
| `name` | Lowercase, the pattern of adapter names in use today. Registration refuses the name `infrahub` and a name longer than 128 characters. |
| `version` | A version that can be ordered. Sync records it in its normal form (`v1.0` is recorded as `1.0`). Registration refuses a version whose normal form is longer than 64 characters. |
| `sync_versions` | A version specifier. Sync checks it at the install, at each start and at run start. |
| `python_tag`, `platform` | Must equal what Sync derives from the `WHEEL` files of the carried libraries: `py3` and `any` when all are pure, otherwise the interpreter tag of the Sync image and the one platform of the compiled libraries. Two compiled platforms in one file are refused. At least one tag of each carried library must be a tag that the target supports. The target is the Sync image: its interpreter tag, its Python version and the version of its C library come from `provided_libraries.json`, and the processor type is the one of the Sync process (`x86_64` or `aarch64`). Sync builds the list of supported tags for that target with `packaging.tags` (`cpython_tags` and `compatible_tags`), and not from the computer that runs the check, so the build command gives the same answer on macOS as in the image. A file that holds compiled code (`.so`, `.pyd`, `.dylib`, `.dll`) while every `WHEEL` file states a pure tag is refused. A carried library with no `WHEEL` file is refused. |
| `roles` | Exactly `["source"]` for an adapter file. |
| `allowed_settings` | Setting names, the pattern in use today. |
| `credential_setting_paths` | Each path starts with an allowed setting. No duplicate. |
| `credential_fields` | Both keys are required. `fixed` maps a setting to a field of a stored credential (`token`, `username` or `password`). `by_setting` is `null`, or an object with three keys: `setting` names one allowed setting, `values` gives one such map for each value of that setting that the adapter accepts (the `auth_method` tables of today), and `default` is the value used when a configuration does not state the setting. `default` must be a key of `values`. The order of `values` is the order in which a message lists the accepted values. A declaration states a non-empty `fixed` or a `by_setting`, not both. Each key of a map is one setting name, with no dot, and must be one of `credential_setting_paths`. |
| `incremental_extraction` | Boolean. |
| `rules` | Names of rules that this Sync release knows. An unknown name is refused. Format 1 knows `relative-mapping-endpoints`. |
| `entry` | `module:Class` for the adapter class and the model base. The module must be inside the file. |
| `request_error_modules` | Module name prefixes that mark an error as a request error of the vendor client. |

An unknown field is refused. A later format version adds fields. Sync checks `format_version` before
the other fields, so a document of a later format is refused with `adapter-format-unsupported` and not
for a field that format 1 does not know.

Example of `credential_fields` for an adapter with an `auth_method` setting:

```json
{
  "fixed": {},
  "by_setting": {
    "setting": "auth_method",
    "default": "none",
    "values": {
      "none": {},
      "basic": {"username": "username", "password": "password"},
      "bearer": {"token": "token"}
    }
  }
}
```

## A declaration stored in the Sync package (removed)

*Removed on 2026-12-07 (FR-002, FR-076, FR-100, record 0069): the Sync package holds no adapter and no declaration.
Whether the declaration in an adapter directory accepts `destination_write_operations` is not known.*

The same document, read by a second model (`PackagedDeclaration`; an adapter file is read by
`AdapterFileDeclaration`). The differences:

- It has no `version`, `sync_versions`, `python_tag` or `platform`: the adapter has the version of
  Sync. Each of the four is refused as an unknown field.
- `entry` is optional.
- `destination_write_operations` is an optional list of `create`, `update` and `delete`. It can be
  stated only with the role `destination`. An adapter file cannot state it.

## The declaration of the Infrahub adapter

*Changed on 2026-12-07 (FR-002, FR-011, record 0069): the Infrahub adapter is a project of
`opsmill/infrahub-sync-adapters`, and its declaration is in its adapter directory, in the same format as the other
adapters. It states the role `destination`. These points are not known:*

- *whether it also states the role `source`, as the declaration in the Sync package did;*
- *how Sync recognises the Infrahub adapter: by its name, or by its address and directory (FR-011);*
- *where its schema accessor, its access accessor and its lineage check are, now that the whole module leaves the
  Sync package.*

*The text below describes the declaration in the Sync package before 2026-12-07.*

A declaration stored in the Sync package, `infrahub_sync/adapters/infrahub.adapter.json`. It states
`"roles": ["source", "destination"]`, and it is the only declaration that may: Sync accepts both roles
only under the name `infrahub`. It states `"destination_write_operations": ["create", "update"]`. It
has no `entry`. Its schema accessor, its access accessor and its lineage check stay code in Sync.
Whether the destination schema can be validated is not a field: it is true when Sync has a schema
accessor for the adapter.

## The declarations in the Sync package (removed)

*Removed on 2026-12-07 (FR-002, FR-076, record 0069): the Infrahub adapter and `genericrestapi` leave the Sync
package, which holds no declaration.*

The Sync package holds the declaration of the Infrahub adapter, `infrahub_sync/adapters/infrahub.adapter.json`,
and, since 2026-11-30, the declaration of the generic REST API adapter, which returns to the Sync package as a
provided library (FR-076), in the same form as a declaration stored in the Sync package. The declaration of a source adapter is in its adapter
file only. Until each source adapter moved to its own adapter file (T063 to T072), its declaration was
stored in the Sync package as `infrahub_sync/adapters/declarations/<name>.adapter.json`; the directory
and its reading are removed (T073).

## Checks of an install

*Changed on 2026-12-07 (FR-015, FR-067, FR-075, record 0067): the checks applied to an adapter file; they now apply
to the source that the Sync API fetches from Git, before anything is stored. The install refuses, names the cause,
and makes no version active, when:*

- the declaration is missing, cannot be read, or has a format version that this Sync release does not read;
- the running Sync is outside the `sync_versions` range of the declaration;
- a library that the adapter carries requires a library that Sync provides, at a version that the running Sync does
  not satisfy;
- the adapter carries a library that Sync provides;
- the project has no `uv.lock`, or its lock takes a library from a local path, Git or a URL
  (`adapter-source-local-path`, which names the dependency and the condition it fails; FR-075). A `directory`
  source is accepted when both conditions hold (record 0073):
    - its path, resolved from the adapter directory, stays inside the fetched repository and outside the adapter
      directory, and is a directory of the commit;
    - it has no build step of its own: no `setup.py`, and `name`, `version` and `dependencies` stated as static
      values of `[project]`.

  An `editable` or `virtual` source, which is what a uv workspace member gets, and a `path` source are refused;
- the stored source would be larger than the size limit (FR-091);
- the source contains a module with the name of a module that Sync or a provided library has
  (`adapter-module-collision`);
- the package of the adapter holds compiled code (`adapter-compiled-code-not-supported`, FR-067).

A name and version that is known with another checksum is refused with `409 adapter-version-exists` (FR-014).

*Removed on 2026-12-07: `adapter-name-reserved` (FR-020), `adapter-platform-mismatch`, `adapter-file-unreadable` and
the file limits of `adapter-file-too-large`. These points are not known (FR-015):*

- *whether the install checks that the lock holds a wheel and a hash for each platform of the image;*
- *whether the checks of `adapter-file-unexpected-member` and `adapter-file-record-mismatch`, for content that would
  run or be imported without the adapter asking for it or for a file that no carried library and no part of the
  adapter accounts for, apply to an installed directory;*
- *the order of the checks, the refusal code of the size limit, and which codes of the tables below stay.*

*The text below describes the checks of an adapter file before 2026-12-07.*

The install (of a prebuilt file and of the file of a build job) and the build command apply all of them. A failure
names its cause.

| Code | Cause |
| --- | --- |
| `adapter-file-unreadable` | Not a zip archive, or a member breaks the archive rules. |
| `adapter-file-too-large` | A size or member limit is exceeded. The message names the limit. |
| `adapter-declaration-missing` | No `infrahub-sync-adapter.json` at the root. |
| `adapter-declaration-invalid` | The document breaks a rule of the table above. The message names the field. |
| `adapter-format-unsupported` | `format_version` is not one this release reads. |
| `adapter-sync-version-unsupported` | `sync_versions` does not include this Sync version. The message names both. |
| `adapter-platform-mismatch` | Tag or platform differs from the Sync process. The message names both. |
| `adapter-library-provided` | The file carries a library that Sync provides. |
| `adapter-library-version` | A requirement on a provided library, on Sync or on a carried library is not met. The message names the library, the specifier and the provided or carried version. Requirement markers are evaluated for the target, with each extra that a requirement of the file asks for. |
| `adapter-library-missing` | A requirement names a library that is neither provided nor carried. |
| `adapter-module-collision` | A top-level module or package in the file has the name of a module or regular package that Sync provides, of a module of the Python standard library, or of a package of Sync (`infrahub_sync`, `opsmill_prefect_extras`); or a member under a namespace package that a provided library also uses has the path of a file that the provided library installs, or is the `__init__.py` of that namespace; or a module file at the root (`<name>.py`, a compiled `<name>.*.so`, `<name>.pyc`) has the name of such a namespace package, which it would replace. The standard library names are those of the interpreter that runs the check. |
| `adapter-file-unexpected-member` | A member that no carried library and no part of the adapter accounts for, a carried library with no `*.dist-info`, a file that Python would run or import by itself, Python byte code or a `__pycache__` directory, a carried library that declares an entry point in the group `infrahub_sync.adapters`, a `*.dist-info` directory with no `METADATA` or no `RECORD`, a library carried twice, or a requirement or a version that cannot be read. A member is a file of the adapter's package when it is below a top-level package that `entry` names. A `RECORD` may list a file that the archive does not hold. |
| `adapter-file-record-mismatch` | A `RECORD` line states a `sha256=` hash that differs from the content of the member that it names. The message names the members. |
| `adapter-entry-outside-file` | A module named by `entry` is not in the file. |
| `adapter-compiled-code-not-supported` | A file of the package of the adapter (below a top-level package that `entry` names) holds compiled code (`.so`, `.pyd`, `.dylib`, `.dll`). An adapter with compiled code of its own is not supported in 3.0 (FR-067). Compiled code in a carried library is accepted. |

No check of the build command imports the adapter: the load check of the earlier build command
(`adapter-load-failed` at build time) is removed with the second build path (fourth session of 2026-11-30). A run
still refuses an import that fails with `adapter-load-failed` (contracts/http-api.md).

The install alone applies these:

| Code | Cause |
| --- | --- |
| `adapter-name-reserved` | The declaration names `infrahub` or `genericrestapi`, or a name of `image_adapters.json` while the source is not a release tag of the OpsMill repository and is not a prebuilt file sent with the option `allow_reserved_name` (FR-020). The message names it. |
| `adapter-version-exists` | The name and version is known with another checksum. |

The install applies the checks in this order, to a prebuilt file and to the file of a build job, and the first
check that fails gives the code of the refusal:

1. The size of the request body (`adapter-file-too-large`), for a prebuilt file.
2. The archive rules, and the limits on the unpacked size and on the members.
3. The declaration, then the reserved names (`adapter-name-reserved`).
4. `sync_versions`.
5. The checks that need the provided libraries: libraries, modules, members, platform and `entry`.
6. `adapter-version-exists`.

The names `infrahub` and `genericrestapi` are never installed: both adapters are part of Sync, and Sync selects
their code by name. The names of the list that the image build wrote (`image_adapters.json`) are reserved
(FR-020). An install under a reserved name is accepted only from an adapter source whose address is the OpsMill
repository (`https://github.com/opsmill/infrahub-sync`; any letter case of the scheme and of the host, one trailing
`/` and one trailing `.git`, also `.git/`, are the same repository, so the clone address counts, and the path is
compared as written otherwise), at a release tag of that repository, which is any tag of it; Sync records the commit that the tag resolves to, and refuses a commit identifier alone for a reserved
name. A prebuilt file under a name of the list is accepted only when the administrator gives the option
`allow_reserved_name` of `POST /api/adapters/install/file` (`adapters install --file FILE --allow-reserved-name`;
decision of 2026-12-01): the administrator takes the origin of the file on trust, and the history entry and the
event record `reserved_name_override`. The option is not offered for a source archive, a project directory or an
adapter source. Every other install under a reserved name, and every install under `infrahub` or `genericrestapi`
with or without the option, is refused with `adapter-name-reserved`, which names it, after the check of the
declaration (3) and before the other checks. A start also installs or adds a file under a reserved name, from the
image.

The refusal carries the cause in `details` of the error envelope, so that a client can show it without
the message:

| Code | `details` |
| --- | --- |
| `adapter-file-too-large` | `limit` (`file-bytes`, `unpacked-bytes` or `members`) and `maximum`, the value of the limit. |
| `adapter-declaration-invalid`, `adapter-format-unsupported` | `field`, the dotted path of the field, when one field breaks the rule. |
| The codes of the checks 4 and 5 | `findings`, a list of every finding of that check, each with its `code` and its `message`. The code of the refusal is the code of the first finding. |

A message and a finding hold names and versions that the file states (the adapter, a library, a module, a
member path, a version specifier). They hold no other content of the file.

## `provided_libraries.json`

*Kept on 2026-12-07 (FR-006, FR-098): `infrahub_sync/provided_libraries.json` stays the published list. The first
step of a Sync release fixes it, and a workflow of `opsmill/infrahub-sync-adapters` then locks each adapter again
against those versions (FR-048a). The bullets below that name the build command describe the model before
2026-12-07.*

```json
{
  "sync_version": "3.0.0",
  "python_tag": "cp313",
  "python_version": "3.13",
  "glibc_version": "2.36",
  "libraries": [
    {"name": "httpx", "version": "0.28.1", "modules": [{"name": "httpx", "namespace": false}]},
    {"name": "opentelemetry-api", "version": "1.0.0", "modules": [{"name": "opentelemetry", "namespace": true, "paths": ["opentelemetry/trace/__init__.py"]}]}
  ]
}
```

- `python_version` and `glibc_version` describe the Sync image. Sync reads them to evaluate requirement
  markers and to list the tags that the image supports.
- Limit: the list records the Python series of the image (`3.13`), not its full version. Sync and the
  build command evaluate a marker on `python_full_version` for the first release of the series
  (`3.13.0`), and `uv` does the same for `--python-version 3.13`. The image runs a later release: the
  Dockerfile names the base image by its digest, and the repository records only a lowest release
  (`RUNTIME_PYTHON_FLOOR` in `tests/image/test_version_policy.py`, 3.13.14). So a requirement such as
  `x ; python_full_version >= "3.13.5"` is read as not applying, although it applies in the image.
    - The task that writes the list cannot know the full version without running the image, so the
      list does not record it.
    - To remove the limit, record the full version when the image is built or tested, and give it to
      the marker environment and to `--python-version` together. Not decided.
- `modules` holds the top-level names that Python can import. A name is a namespace when no provided
  library installs it as a module or as a package with an `__init__.py`.
- `invoke adapters.provided-libraries` writes the file. It exports the service profile of `uv.lock`
  (`uv export --frozen --extra service --no-dev --no-emit-project`), installs it for Linux and CPython 3.13
  into a temporary directory, once for `x86_64` and once for `aarch64`, and reads each `RECORD`. It stops
  when the two processor types give different lists. It does not read the environment of the developer.
- `tests/test_provided_libraries.py` fails when a distribution or a version differs from `uv.lock`.
- `sync_version` is the version of `pyproject.toml` when the file is generated. Sync uses the version of
  the installed Sync distribution instead when there is one.

## `image_adapters.json` (removed)

*Removed on 2026-12-07 (FR-032a, FR-099, record 0068): the Sync image carries no adapter. A data file in the Sync
Python package replaces `/opt/infrahub-sync/image_adapters.json`; see
[maintained-adapters-list.md](./maintained-adapters-list.md).*

The list that the image build wrote (FR-032a). It holds the name, the version and the SHA-256 of each adapter
file that the image carries, and the start installs or adds no other file. Every image holds it at
`/opt/infrahub-sync/image_adapters.json`, and bootstrap reads it there and nowhere else (decision 4). Its names
are the reserved names of FR-020. A Sync release has one image for each processor type, and the list of each
image is attached to the release unchanged, as `image_adapters.linux-amd64.json` and
`image_adapters.linux-arm64.json`: an adapter with compiled libraries has another SHA-256, and so another version,
on each processor type. The list is rendered in the documentation, and the release notes name the maintained
adapter versions that the lists name, with the processor type when the two versions differ (decision K). `maintained_adapters.json`, which listed the reserved names, is
removed (decision F).

```json
{
  "image_adapters": [
    {"name": "netbox", "version": "1.5.0.dev0+g3f9a1c2e", "sha256": "<64 hexadecimal characters>"}
  ]
}
```

- The list may be empty. A checksum is listed once, and a name and version is listed once. `sha256` is
  64 lower-case hexadecimal characters. An unknown field is refused.
- The file in the repository holds an empty list. `invoke adapters.build-all --output DIRECTORY` and the
  build of the image write it again: both run `infrahub_sync/adapter_files/image.py`, which builds the
  adapter file of each adapter project under `adapters/`. An adapter project is a directory of `adapters/`
  that holds a `pyproject.toml`.
- The build of the image writes the list to `/opt/infrahub-sync/image_adapters.json`. The copy in the installed Sync
  package and the setting `INFRAHUB_SYNC_DEV_IMAGE_ADAPTER_LIST` are removed (decision 4).
- A file that is built from the source of the commit gets a development version:
  `<version of the project>.dev0+g<eight characters>`. The eight characters are the first ones of the
  SHA-256 of the file that the project gives with its own version. The same source gives the same version
  and the same bytes at each build. Changed source gives another version, so a deployment that starts a
  rebuilt image adds a new adapter version and does not meet `adapter-version-exists`.
- A project whose own version is a development version or has a local part is refused by this build.
- A development version is ordered before the version of the project (`1.5.0.dev0+g3f9a1c2e` is before
  `1.5.0`). Two development versions of one project version are ordered by their eight characters, and
  not by the time of their build.

## The adapter files that a start installs or adds (removed)

*Removed on 2026-12-07 (FR-031, FR-032, FR-099, record 0068): a start installs no file of the image. Bootstrap
installs the Infrahub adapter, and the migration at a start installs the listed version of an adapter that cannot
run; see [maintained-adapters-list.md](./maintained-adapters-list.md). A start that cannot install continues
(FR-097), so `image-adapters-not-registered` no longer stops the start.*

The bootstrap job handles the adapter files of `/opt/infrahub-sync/adapters/` after it has restored the
schedules and before it writes the bootstrap record. For each file named `*.adapter.zip`:

1. A file whose SHA-256 is not in `/opt/infrahub-sync/image_adapters.json` is skipped, with one log line.
2. The file passes the checks 2 to 5 of an install, with the default limits. The name and the version of its
   declaration must be those that the list states for its SHA-256.
3. A name and version that has a row in any state is left as it is: a version that an administrator removed,
   or whose file was removed automatically, is not added again. When the row holds another checksum, one log
   line says so.
4. Otherwise, by the start rule (FR-032, decision E):
    - when the adapter has no active version, or its active version cannot run under this Sync release, the
      file is stored, recorded with the origin `image` by the reserved actor `sync:bootstrap`, and made active.
      The start validates and warns as an install does, writes the history entry with the action `start` and the
      event `adapter.installed`, and logs one warning line with the number of configurations that are not valid;
    - otherwise the file is stored and recorded with the origin `image` as a kept version that is not active.
      When its version is ordered after the active version, the start logs that a newer maintained version is
      available, and the adapter list and the health check show it.
5. After each adapter, the start removes the files that FR-058 no longer keeps, as an install does.

A listed file that fails a check, or that cannot be stored or recorded, does not stop the other files.
Each such file has one log line with a code. The job then fails with `image-adapters-not-registered` and
writes no bootstrap record, so the Sync API and the worker do not start. The codes that are not a check
of the table above:

| Code | Cause |
| --- | --- |
| `image-adapter-list-mismatch` | The declaration states another name or version than the list states for the SHA-256 of the file. |
| `object-store-unavailable` | The file could not be stored. |
| `product-store-unavailable` | The row could not be read or written. |

A directory that does not exist or that holds no adapter file is not a failure. A second run with the same image
writes nothing.

The start now decides which adapter version runs, which record 0060 and research R14 said that bootstrap must
not do. Decision E changes that rule (research R25).

## The source archive (removed)

*Removed on 2026-12-07 (FR-060, FR-099): `adapters install DIRECTORY`, the upload routes and the source archive are
removed. An install always names an adapter source (FR-061). The stored source replaces what a build job read.*

What `infrahub-sync adapters install DIRECTORY` sends, and what a build job reads (FR-060).

- One zip archive with the archive rules of "The archive" above: regular files only, no link, no absolute path,
  no `..` component, stored or compressed with deflate. At most 16 MiB as a file
  (`INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES`), and at most the unpacked limits of an adapter file.
- The root holds `pyproject.toml`, `uv.lock` and `infrahub-sync-adapter.json`, and one directory: the top-level
  package that `entry` of the declaration names. Any other member is refused with `adapter-source-invalid`.
- No byte code, `.pth`, `sitecustomize.py` or `usercustomize.py`, as for an adapter file.
- A file with compiled code in the package (`.so`, `.pyd`, `.dylib`, `.dll`) is refused with
  `adapter-source-compiled-code`: an adapter with compiled code of its own is not supported in 3.0 (FR-067).
- The lock must not take a library that the file would carry from a local path, a Git repository or an address:
  the Sync API refuses the archive with `adapter-source-local-path` before it stores it, and names the library and
  the condition it fails (FR-075). A `directory` source inside the fetched repository with no build step of its
  own is accepted (record 0073); its files are read from the same commit, as "The stored source of an adapter
  version" states. `infrahub-sync` and the provided libraries are not
  carried, so their source in the lock is not read (the adapter projects of this repository name Sync by the path
  of the repository root).
- An adapter source is read as the same files from the tree of the commit, below the directory of the request
  (the root of the repository without one): the three root files and the regular files of the package that
  `entry` names, as `adapters install DIRECTORY` packs them. The other files of the directory (tests, a changelog),
  symbolic links, submodules and byte code are not read. The same rules apply to them, the limits of a source
  archive on the count and the unpacked size of the files among them (`adapter-source-invalid`), and a refusal
  ends the build job.

## The build (removed)

*Removed on 2026-12-07 (FR-045, FR-046, FR-067a, FR-081, FR-099, record 0067): the build worker, the build job and
the build process are removed. The Sync API fetches the source from Git, with the token used only in its own `git`
processes (FR-062, FR-069), and each worker installs the locked wheels itself (see "The installed directory on a
worker"). The environment of each `uv` and `git` process is in FR-073 and FR-073a.*

The one build code (FR-081) turns a source into an adapter file without running code of the project (FR-064 to
FR-067b, FR-073). Its callers are the build job of a worker, the stage of the image build that builds the
maintained adapters, the CI job `adapters`, and `infrahub-sync adapters build`; each caller other than the worker
reads the project from a directory and names its package index itself. The build worker (FR-068c) reads its package indexes, their
netrc file, the proxy and the certificates from its own environment (FR-068, FR-073a). It produces a file that follows every rule
of this contract, so the install checks it as any other file. It has three steps, each in its own process.

**The read of the source (worker, network).** For a source archive, the worker reads the archive from the object
store. For an adapter source, the worker runs `git` (FR-079) over HTTPS with the address of the adapter source and
its token, which the Sync API releases for the job (FR-069), reads the tree of the commit below the directory, and
records the commit SHA. The token is sent to that address only, and is discarded after the step: it is the header
`Authorization: Basic` of the requests below that address, given to `git` in its environment
(`http.<address>.extraHeader` through `GIT_CONFIG_COUNT`), never on a command line, in the address or in a file.
`git` gets no other environment of the worker, except the certificates (`GIT_SSL_CAINFO`) and the proxy variables
that the worker's environment sets (FR-073a, second session of 2026-12-02). It follows no redirect, uses the `https`
protocol only, runs no hook, reads no submodule and checks nothing out: the repository is bare, and the files are
read from its objects.

**The download step (worker, network, no code of the project).**

1. Read `pyproject.toml`, `uv.lock` and the declaration as data. `pyproject.toml` must state `[project] name`,
   `version` and `dependencies` as static values; a value listed in `dynamic` is refused, because only a build
   backend could compute it. `[build-system]`, `[tool.uv]` and every other tool table are not read, except
   `[tool.infrahub-sync.adapter-build]`, where `installer-arguments` is refused (FR-066).
2. Read the lock as TOML, and walk the requirements of the project for the target of the checks (CPython, the
   Python version of the image, Linux, the processor type of the worker), evaluating each marker. Leave out
   `infrahub-sync` and the provided libraries, as `adapters build` does (contracts/cli.md). Refuse a library whose
   source in the lock is not a package index (`adapter-source-local-path`). Every wheel comes from an index that the
   build network settings of the worker name (FR-065, FR-068): the index that the lock records for a library is read
   only when the settings hold that address (step 4).
3. For each library, choose a wheel of the recorded version whose tags the target supports and whose SHA-256 the
   lock records. No such wheel ends the job with `adapter-library-no-wheel`.
4. Install the wheels with `uv` (FR-079) into a new directory of the step: `uv pip install --target` with
   `--no-config`, `--no-deps`, `--only-binary :all:`, the SHA-256 of the lock for each wheel, and the target as
   `--python-platform` and `--python-version`. The step does not rely on the order in which `uv` reads indexes: for
   each library it uses the index that its `uv.lock` entry names when that address is the main index or an
   additional index of the settings; otherwise the main index, and when the main index does not hold the locked
   file, each additional index in its order. It runs `uv` once for each index, with only that index and the user
   name and password that the netrc file of the worker gives for the host of that index. `uv` trusts the
   certificates of `INFRAHUB_SYNC_CA_CERTIFICATES` (`SSL_CERT_FILE`). `uv` reads the index and the file addresses
   that its pages give, checks each SHA-256 and unpacks each wheel; installing a wheel runs no code. The SHA-256
   values of `uv.lock` bind every file, so an additional index cannot provide another file (fifth session of
   2026-11-30). A caller other than the worker names its indexes itself: the image stage and CI pass
   `https://jawah.github.io/urllib3.future/isolation/simple/` as an additional index (FR-082). The environment of
   `uv` is built for each run, and holds only: the certificates, the user name and the password of its one index,
   and the proxy variables that the caller's environment sets (`HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY` and their
   lower-case forms). No other environment holds a credential (FR-073, FR-073a, first and second sessions of
   2026-12-02). A wheel with another SHA-256 ends the job with `adapter-library-hash-mismatch`.

**The build process (no network, no credential, empty environment).**

1. Copy the libraries that the download step installed into the tree of the file, under the archive rules.
2. Copy the files of the package of the adapter from the source, and write its `*.dist-info` (`METADATA` with the
   name, the version and the requirements of `pyproject.toml`; `WHEEL` with `py3-none-any`; `RECORD`).
3. Write the declaration with the derived tag and platform, and the archive in the fixed member order.

The build process starts in a process group of its own; the time limit (`INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS`)
ends the group, and the download step is ended the same way. The build imports nothing and runs no load check:
the first import is in a run (FR-064).

**The target.** The download step and the build process take a target: the processor type and the Python version.
The build job of a worker targets the platform and the Python version of that worker (spec.md, second session of
2026-11-30, answer 9). `adapters build` (`--platform`, `--python-tag`), the image stage (both processor types of the
image) and the release workflow (one file for each processor type) name theirs.
