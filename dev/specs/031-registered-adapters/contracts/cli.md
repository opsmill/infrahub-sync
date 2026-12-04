# Contract: CLI

Revised on 2026-11-30 for one active version of each adapter ([spec.md](../spec.md), the two sessions of
2026-11-30). `adapters register`, `adapters move`, `configs move-adapter` and `configs version --adapter-version`
are removed. `adapters install`, `adapters activate`, `adapters history`, `adapters build-status`,
`adapters sources` and `adapters package-index` are new. There is no rollback command: `adapters activate` makes
any kept version active.

Changed on 2026-12-02 (second session of [spec.md](../spec.md)): `adapters package-index` is removed; the
deployment sets the package indexes, the proxy and the certificates of a build in the environment of the worker;
`adapters install DIRECTORY` and `adapters install --source` are refused in prebuilt-only mode; `whoami` prints
`source_builds`.

A command group, `infrahub-sync adapters`, in its own module as `cli_credentials.py` is. Every command except
`build` is a Sync API client command (FR-048). `build` runs the one build code of the worker locally (FR-081).

## `infrahub-sync adapters list`

```text
infrahub-sync adapters list [--name NAME] [--limit N] [--cursor CURSOR] [--json]
```

One row for each adapter: name, active version, origin, whether the active version supports this Sync version,
the number of kept versions, the number of configurations, and the newer maintained version when a start added
one (decision E).

- The origin column is `from the Sync image` or `installed by an administrator`, followed by the kind of the
  source (`archive`, `adapter-source <name> <reference> <directory> <commit>`, `file`) (decision F).
- The support column is `supported` or `not-supported`.
- When the deployment has no adapter, the command prints `no adapter is installed` on standard error and exits 0.
- The command prints one page. When more adapters follow, it prints
  `more adapters: rerun with --cursor <cursor>` on standard error.
- `--json` prints the answer of the Sync API.
- Safe (decision 7).

## `infrahub-sync adapters show`

```text
infrahub-sync adapters show NAME [VERSION] [--declaration] [--json]
```

- Without `VERSION`: the adapter page (`GET /api/adapters/{name}`): the active version with its origin and
  source, the kept and removed versions, the newer maintained version, and the configurations that are not valid
  with the active version. The origin of a version installed from a prebuilt file under a reserved name with
  `--allow-reserved-name` ends with `file under a reserved name` (decision of 2026-12-01).
- With `VERSION`: the fields of that version, whether it is active and kept, and with `--declaration` the
  declaration as JSON, after the fields.
- `--json` prints the answer of the Sync API.
- Safe (decision 7).

## `infrahub-sync adapters history`

```text
infrahub-sync adapters history NAME [--limit N] [--cursor CURSOR] [--json]
```

One row for each install, activation and activation by a start, newest first: the time, the action, the version,
the version before, the actor, the source, whether the file is still kept, the number of configurations that were
not valid, and the reason. The source of a prebuilt file installed under a reserved name with
`--allow-reserved-name`, and of an activation of such a version, is `file under a reserved name`. Safe.

## `infrahub-sync adapters install`

```text
infrahub-sync adapters install DIRECTORY --reason TEXT [--check] [--yes] [--no-wait] [--idempotency-key KEY] [--json]
infrahub-sync adapters install --file FILE --reason TEXT [--allow-reserved-name] [--check] [--yes]
                               [--idempotency-key KEY] [--json]
infrahub-sync adapters install --source NAME --ref REFERENCE [--directory PATH] --reason TEXT [--check] [--yes]
                               [--no-wait] [--idempotency-key KEY] [--json]
```

Exactly one of `DIRECTORY`, `--file` and `--source` is given; otherwise exit 2 with no request sent.

- Prebuilt-only mode (FR-068a, second session of 2026-12-02): with `DIRECTORY` or `--source`, with or without
  `--check`, the command first reads `GET /api/me`. When `source_builds` is `false`, it exits 1 with the code
  `adapter-source-builds-disabled` and its message, which names the prebuilt adapter file, `adapters build` and
  `adapters install --file`. It packs nothing and sends no install request. When the Sync API refuses the request
  anyway (the setting changed in between), the command prints the same code and message and exits 1. `--file` does
  not read the setting.
- `DIRECTORY` is an adapter project. The command reads `infrahub-sync-adapter.json` to find the package of the
  adapter (the top-level package that `entry` names), and packs into one source archive: `pyproject.toml`,
  `uv.lock`, `infrahub-sync-adapter.json` and the regular files of that package. It packs nothing else: no
  virtual environment, no test, no byte code and no symbolic link. A project with no `uv.lock` exits 1 with the
  message `the project has no uv.lock` and the remedy `uv lock`, with no request sent (FR-060). The command sends
  the archive to `POST /api/adapters/install/source`.
- `--file` sends a prebuilt adapter file to `POST /api/adapters/install/file`. No build job runs.
- `--allow-reserved-name` applies to `--file` only (decision of 2026-12-01): it sends `allow_reserved_name=true`, so
  that a file whose declaration names an adapter of the Sync image, such as a file attached to an adapter release,
  is installed at a site with no network. With `DIRECTORY` or `--source` it exits 2 with no request sent. When the
  answer holds `reserved_name_override: true`, the command prints on standard error `warning: the adapter name
  NAME is reserved: the Sync image carries this adapter. Version VERSION is installed from a prebuilt file because
  of --allow-reserved-name; Sync does not check where the file comes from, so its origin is taken on trust` (with
  `--check`: `would be installed`). With a name that is not reserved, the option changes nothing and the command
  prints no warning. `infrahub` and `genericrestapi` stay refused.
- `--source` names an adapter source (`adapters sources`), with `--ref` (a tag or a full commit SHA; a release tag of
  the OpsMill repository, which is any tag of it, for a reserved name, FR-020) and an optional
  `--directory`, and sends them to `POST /api/adapters/install/adapter-source`. The command never reads or sends a
  token. `--source` without `--ref`, and `--ref` or `--directory` without `--source`, exit 2 with no request sent;
  a reference or a directory outside the rules of the route exits with no request sent.
- For a source, the command prints the identifier of the build job, then waits: it reads
  `GET /api/adapter-builds/{build_job_id}` until the job is `built` or `failed` and the install has a result, and
  prints each state once. With `--no-wait` it prints the identifier and exits 0; `adapters build-status` reads the
  result later.
- The result: the name, the version, the checksum, the version that was active before, and the warning of
  FR-053: one line for each configuration that is not valid with the new version, with its versions and the
  schedules that name them, one `finding: version N: CODE: LOCATION` line for each finding (at most twenty for a
  configuration), and the counts. For `adapter-version-not-validated`, the hint names `configs version` and
  `schedules change`.
- Exit 0 when the version became active, also when configurations are not valid: the warning is printed on
  standard error too. Exit 1 when the install or the build job was refused or failed; the command prints the code
  and the message of the cause. On `adapter-source-local-path` the message names the dependency and says to
  publish it to the package index (FR-075). On `adapter-name-reserved` it names the reserved name (FR-020), and the
  message names `--allow-reserved-name` for a prebuilt file.
- `--check` prints the same result and changes nothing (FR-055). For a directory or an adapter source it runs no
  build, and prints `libraries not checked: --check reads only the declaration`. For an adapter source it waits for
  the job of the worker that runs the check; that job record is stored, marked as a check.
- Without `--yes` and without `--check`, the command asks for confirmation. When standard input is not a
  terminal, it sends no request and exits 2, as `credentials delete` does.
- Without `--idempotency-key`, the command makes a new key for each run and prints it before the request.
- Administrator level required. Human approval required; with `--check`, safe (decision 7).

## `infrahub-sync adapters build-status`

```text
infrahub-sync adapters build-status BUILD_JOB_ID [--wait] [--json]
```

Prints the state of a build job and, once it has one, the result of its install, in the form of
`adapters install`. With `--wait` it waits as `adapters install` does. Safe.

## `infrahub-sync adapters activate`

```text
infrahub-sync adapters activate NAME VERSION --reason TEXT [--check] [--yes] [--idempotency-key KEY] [--json]
```

- Makes the kept version `VERSION` active for every configuration (FR-056): an earlier one, a newer one, or the
  version that a start added. It builds nothing and reads no address outside the deployment.
- Prints the result as `adapters install` does, and exits the same way. The history records the activation with
  the account.
- On `adapter-version-not-kept`, the message says that the file was removed and that an install of the same
  version stores it again.
- Without `--yes` and without `--check`, the command asks for confirmation, as `adapters install` does.
- Administrator level required. Human approval required; with `--check`, safe (answer 3 of the second session of
  2026-11-30, which replaces the rollback label of decision 7).

## `infrahub-sync adapters remove`

```text
infrahub-sync adapters remove NAME VERSION --reason TEXT [--yes] [--idempotency-key KEY]
```

- Removes the file of a kept version that is not active (FR-042).
- Without `--yes`, the command asks for confirmation. When standard input is not a terminal, it sends no
  request and exits 2.
- Prints the idempotency key before the request, then the name, the version, the state and the checksum.
- On `adapter-version-active`, prints that the active version cannot be removed and names `adapters activate` and
  `adapters install`, and exits 1.
- Administrator level required. Human approval required (decision 7). It cannot be reversed without the file or
  the source.

## `infrahub-sync adapters sources`

```text
infrahub-sync adapters sources list [--json]
infrahub-sync adapters sources show NAME [--json]
infrahub-sync adapters sources create [NAME] --address URL [--token-stdin | --public] [--idempotency-key KEY]
infrahub-sync adapters sources set-token NAME [--token-stdin | --remove] [--idempotency-key KEY]
infrahub-sync adapters sources delete NAME [--yes] [--idempotency-key KEY]
```

- Manage the adapter sources (FR-072). `list` prints the name, the address and whether a token is set; never the
  token.
- A token is read from a prompt that does not echo, or from standard input with `--token-stdin`, as
  `credentials create` reads a value. No command takes a token as an argument or prints one.
- `create --public` creates the adapter source of a public repository, with no token (chunk 9 of Phase 11).
- `create` without `NAME` computes the name from the address with the rule of
  [adapters-page-decision.md](../adapters-page-decision.md), "The name of a new adapter source", as the web
  interface does: it reads `GET /api/adapter-sources` to add `-2` or `-3` to a name that is taken, and prints
  `name_from_address: <name>` before the request. An address with no repository path is refused with exit code 2
  before any `POST`. With `NAME`, nothing changes. The Sync API is unchanged: `POST /api/adapter-sources` still
  requires `name` (decided by the product owner on 2026-12-01).
- `set-token --remove` removes the token. The address of an adapter source does not change; to change it, delete
  the adapter source and create another.
- `delete` asks for confirmation without `--yes`; it is refused with `adapter-source-in-use` while a build job of
  the adapter source is `waiting` or `building`.
- Administrator level required. In `AGENTS.md`, the commands that change need human approval, and `list` and
  `show` are safe (third session of 2026-11-30).

## `infrahub-sync adapters package-index` (removed)

Removed on 2026-12-02 (second session of [spec.md](../spec.md), FR-068): `show`, `set`, `add-index` and
`remove-index`, with their labels in `AGENTS.md`. The command group no longer exists, so Typer answers it as an
unknown command. The deployment names the package indexes in the environment of each worker (see "Environment of
the deployment"); for example, `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS=https://jawah.github.io/urllib3.future/isolation/simple/`
lets a worker build `ipfabricsync` from source, and the version of the image runs without it (FR-082).

## `infrahub-sync adapters build`

```text
infrahub-sync adapters build DIRECTORY [--output DIRECTORY] [--platform PLATFORM] [--python-tag TAG] [--index URL]
                             [--additional-index URL]...
```

Revised on 2026-11-30 (fourth session): a thin command that runs the one build code of the worker (FR-045, FR-081)
on the computer that runs it, to make a prebuilt adapter file on a computer with network for a site without one.
The image build stage and the CI job `adapters` call the same code. The earlier path of this command through
`uv export`, `uv build` and the build backend of the project, its load check, `installer-arguments` and
`local-projects` are removed.

- Works with no Sync API and no session. Needs the program `uv` on the path, which the download step runs. Exit 1
  with a message when it is missing.
- `DIRECTORY` is an adapter project. The command reads it with the rules of the source archive
  ([adapter-file.md](./adapter-file.md), "The source archive") and refuses with the same codes: no `uv.lock`
  (`adapter-source-lock-missing`), a local path dependency (`adapter-source-local-path`; the path to Sync is
  accepted), `installer-arguments` (`adapter-source-installer-arguments`), compiled code in the package of the
  adapter (`adapter-source-compiled-code`: not supported in 3.0), a dynamic `version` or dependency list.
- `--additional-index` names an additional index of the download step, and can be repeated, as the image stage and
  CI do with `https://jawah.github.io/urllib3.future/isolation/simple/` for `ipfabricsync` (FR-082). The caller names it, never the project.
- `--index` names the main package index of the download step; the default is the public Python Package Index. It holds
  no user and no password.
- The download step passes the proxy variables of the command's environment (`HTTPS_PROXY`, `HTTP_PROXY`,
  `NO_PROXY` and their lower-case forms) to `uv`, as the worker does (FR-073a, second session of 2026-12-02).
- `--platform` is `linux_x86_64` or `linux_aarch64`; `--python-tag` is a CPython tag such as `cp313`. The defaults
  are the interpreter tag of the Sync release that runs the command and the processor type of the computer that
  runs it. A file with no compiled library has the tag `py3` and the platform `any`.
- `--platform` and `--python-tag` are the target of the download step (`--python-platform` and `--python-version` of
  `uv`), so that the command builds for the Sync image from any computer.
- The command runs the three steps of "The build" in [adapter-file.md](./adapter-file.md): the download step with
  `uv`, then the build process with no network and an empty environment. No code of the project runs and nothing is
  imported: there is no load check (FR-046).
- The file is `<name>-<version>-<python tag>-<platform>.adapter.zip` in `--output`, which defaults to the current
  directory. The command applies the checks of the install that need no Sync API ([adapter-file.md](./adapter-file.md),
  "Checks on a file"), prints the path of the file and its checksum, and leaves no file when a check fails.
- Exit 1 with the code of a refusal, as the build job names it (contracts/http-api.md, "Build job causes"), or with a
  code of [adapter-file.md](./adapter-file.md).

## Changes to existing commands

- `runs show` prints the adapter name, version and checksum of the run.
- `configs show` and `configs list` print the adapter name, the active version of that adapter, and whether the
  latest configuration version is valid with it. `configs versions` prints the adapter versions that each
  configuration version was validated with.
- `configs register`, `configs version` and `configs check` print the findings of a refused package, one
  `finding:` line each, in the form that `configs check` prints the findings of a valid answer.
- `configs version` loses `--adapter-version` (decision A). A configuration version is validated with the active
  version.
- `runs list` adds the column `reason: CODE` to a run refused because it could not load its adapter
  (failure type `adapter_unavailable`), with the cause code of its failure record (FR-026c).
- `schedules create` and `schedules change` print the findings when the named configuration version is not
  valid with the active version.
- `schedules list` and `schedules show` show that the runs of a schedule are refused for their adapter, with the
  name of the configuration (FR-026c). Such a refused run does not count toward the failed runs that stop the
  schedule. An install or an activation does not start a stopped schedule again (FR-041a).
    - For a cause of the repair list (contracts/http-api.md), `schedules show` prints the lines
      `waiting_for_adapter_action` (the name of the configuration, or its identifier when the package has no
      name), `adapter_action_adapter`, `adapter_action_reason` and `adapter_action_refused_run_id`. The hint on
      standard error names `runs show <run>`, `adapters install` and `adapters activate`.
    - For any other cause, `schedules show` prints `refused_for_adapter`, `adapter_refusal_adapter`,
      `adapter_refusal_reason` and `adapter_refusal_run_id`; the hint names only `runs show <run>`. For
      `adapter-version-not-validated` the hint also names `configs version` and `schedules change`.
- `configs convert` reads the declaration of the named adapter from the Sync API, or from
  `--adapter-file FILE`.
- `whoami` prints `source_builds: true` or `source_builds: false` after `approval_required`, from `GET /api/me`
  (FR-068b, second session of 2026-12-02).

## Development tasks

- `invoke adapters.publish-local`: builds the wheels of the maintained adapter packages (`infrahub-sync-<name>`)
  with a fixed `SOURCE_DATE_EPOCH`, writes them with a generated simple index (PEP 503, with the SHA-256 of each
  file) into `development/package-index/`, and creates the development certificate authority and the certificate of
  the `package-index` service when they are missing. Safe to run again. Publishes nothing outside the computer
  (FR-083).
- The `package-index` service serves the index on the network of the stack (`https://package-index/simple/`) and on
  `127.0.0.1:${PACKAGE_INDEX_PORT:-8443}` for the computer. An author locks a project against
  `https://localhost:8443/simple/` with `SSL_CERT_FILE` set to the development certificate authority bundle that
  `publish-local` writes (`development/package-index/ca.pem`); `uv` reads that variable.
- The presets of `tasks/dev.py`: `preview` and `demo` select the Compose profile `package-index`, and
  `ALL_PROFILES` holds it, so that `dev.destroy` removes the service. `dev.demo` and `dev.preview` run
  `adapters.publish-local`, and both presets set `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS=https://package-index/simple/`
  in the environment of the worker of the development stack. *Changed on 2026-12-02 (second session): `dev.demo`
  added the index through `adapters package-index add-index`.*

## Environment of the deployment

| Variable | Default | Read by |
| --- | --- | --- |
| `INFRAHUB_SYNC_ADAPTER_FILE_MAX_BYTES` | 64 MiB | Sync API, worker |
| `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES` | 256 MiB | Sync API, worker |
| `INFRAHUB_SYNC_ADAPTER_MAX_MEMBERS` | 40000 | Sync API, worker |
| `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` | the scratch directory of the stage; the release Compose file sets `/var/lib/infrahub-sync-unpack` | worker |
| `INFRAHUB_SYNC_ADAPTER_CACHE_MAX_BYTES` | 256 MiB | worker |
| `INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES` | 16 MiB | Sync API, worker |
| `INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS` | 600 | worker, Sync API |
| `INFRAHUB_SYNC_BUILD_INDEX_URL` | `https://pypi.org/simple/` | build worker only |
| `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` | empty: no additional index | build worker only |
| `INFRAHUB_SYNC_BUILD_NETRC_FILE` | unset: no index has a user name or a password | build worker only |
| `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY`, `https_proxy`, `http_proxy`, `no_proxy` | unset | every worker; the build worker passes them to `uv` and `git` |
| `INFRAHUB_SYNC_BUILD_WORK_POOL` | `infrahub-sync-build` | bootstrap, Sync API |
| `INFRAHUB_SYNC_SOURCE_BUILDS` | `true` | Sync API |

The two names `INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES` and `INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS` and their defaults
were accepted by the product owner on 2026-11-30 (second session).

The build worker (second session of 2026-12-02, FR-068c). Build jobs run only on a worker service of their own:

- Bootstrap creates the work pool of `INFRAHUB_SYNC_BUILD_WORK_POOL` and applies a second deployment of the service
  flow bound to it. The Sync API submits each build job, a check included, as a flow run of that deployment.
- The build worker runs `python -m infrahub_sync.service.worker --pool <build pool> --role build`, and admits only
  flow runs of the build deployment whose one parameter is `build_job_id`. The workers that run syncs keep
  `--pool <service pool>` with `--role sync`, the default, and admit only flow runs of the service deployment with
  no `build_job_id`.
- Only the build worker gets `INFRAHUB_SYNC_BUILD_INDEX_URL`, `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` and
  `INFRAHUB_SYNC_BUILD_NETRC_FILE`. A `sync` worker whose environment sets one of them refuses to start and names
  the variable. The proxy variables and the certificates are on every worker.
- With no build worker, a build job ends `failed` with `adapter-build-not-taken` after three time limits of a build.
  A deployment in prebuilt-only mode can leave the build worker out.

The build network and prebuilt-only mode (second session of 2026-12-02, FR-068, FR-068a, FR-073a). The deployment
sets them, and the worker or the Sync API reads them when it starts; a change needs a restart and no image rebuild:

- `INFRAHUB_SYNC_BUILD_INDEX_URL` is the main package index of a build. `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS`
  holds the additional indexes, separated by spaces, in the order in which the download step reads them, as `uv`
  and `pip` separate their own lists of indexes. Each address is HTTPS, with no user, no password, no query and no
  fragment, and no address is named twice.
- `INFRAHUB_SYNC_BUILD_NETRC_FILE` names a netrc file that the deployment mounts from its secrets, for example a
  Compose secret at `/run/secrets/build-netrc` or a Kubernetes Secret mounted as a file. For each index, the worker
  takes the `login` and the `password` of the `machine` entry whose name is the host of the index (letter case not
  significant). A `default` entry is not used. The worker gives the values of one index to the one `uv` process
  that reads that index, as `UV_INDEX_BUILD_USERNAME` and `UV_INDEX_BUILD_PASSWORD`; `uv` never reads the file.
- A value of these three settings that breaks a rule, or a file that cannot be read, ends each build job that the
  worker takes with `adapter-build-worker-settings-invalid`; the log names the variable, never its value.
- The proxy variables are the standard ones. The worker copies each one that its environment sets, unchanged, into
  the environment of `uv` and of `git`, and no other proxy variable (FR-073a). Python clients of the worker and of
  its runs that read these variables use the proxy too, so `NO_PROXY` names each host that is reached without it:
  the Sync API, the object store, the orchestrator, and the sources and destinations of syncs. A proxy address can
  hold a password: no log line or record holds a value.
- The certificates are those of `INFRAHUB_SYNC_CA_CERTIFICATES` (Compose: the host directory, mounted read-only at
  `INFRAHUB_SYNC_CA_DIRECTORY` in the containers). The worker builds one bundle with the public certificate
  authorities and gives it to `uv` as `SSL_CERT_FILE` and to `git` as `GIT_SSL_CAINFO`.
- `INFRAHUB_SYNC_SOURCE_BUILDS` takes the words of `INFRAHUB_SYNC_REQUIRE_APPROVAL` (`true`, `1`, `yes`, `on`,
  `false`, `0`, `no`, `off`, in any case), but unset means `true`. `false` is prebuilt-only mode: the install routes
  from a source archive and from an adapter source are refused with `adapter-source-builds-disabled`, a check
  included. A value that is not accepted stops the Sync API at start, and the message names the variable.

Removed settings:

- `INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS` is removed (decision F).
- `INFRAHUB_SYNC_DEV_IMAGE_ADAPTER_LIST` is removed (decision 4). Bootstrap reads
  `/opt/infrahub-sync/image_adapters.json` in every image.
- `INFRAHUB_SYNC_BUILD_PACKAGE_INDEX` and `INFRAHUB_SYNC_BUILD_PACKAGE_INDEX_CREDENTIAL` of the first revision of
  2026-11-30 are not created. The package index setting of the Sync API that replaced them on 2026-11-30 (answer B
  of the second session) is removed on 2026-12-02 (second session) in favor of the worker settings above.
- `INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS` is the time limit of one build job. When it passes, every process that the
  build started is ended (FR-067a). The Sync API reads it for the waiting limit of a build job: a job that no worker
  took within three time limits ends `failed` with `adapter-build-not-taken`.

An adapter file with compiled code loads only from a directory on a mount that allows loading compiled
code (FR-030a). The release Compose file gives the worker, and no other service, one `tmpfs` mount with
the option `exec` and a size limit at `/var/lib/infrahub-sync-unpack`, and sets
`INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` to it. Its three other writable mounts keep the Docker default
`noexec`. The worker checks the mount before it unpacks the file or verifies a copy.

With `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` set, the worker keeps one unpacked copy of each adapter file in
that directory, named by the checksum of the file, and compares it with the verified file before each run
that uses it (FR-030c, research R24). Before it makes a new copy, it removes unused copies, the one used
least recently first, until the copies and the new one fit within `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES`;
it never removes a copy that a run uses. Without the setting, each run unpacks the file into the
scratch directory of its stage, which is removed when the stage ends.
