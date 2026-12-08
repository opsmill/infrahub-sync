# Contract: CLI

Revised on 2026-12-07 for the Git-only model ([spec.md](../spec.md), sessions of 2026-12-05 and 2026-12-07; records
0067 to 0070). An install always names an adapter source, a tag or a full commit, and a directory (FR-061). These
commands and options are removed:

- `adapters activate` (FR-056);
- `adapters build-status`, because an install uses no build job (FR-062, FR-099);
- `adapters install --file` and `--allow-reserved-name` (FR-063, FR-020, FR-099);
- `adapters install DIRECTORY` (FR-060);
- the `source_builds` line of `whoami` (FR-068b).

*Changed on 2026-12-08 (final fixes):* `adapters build` stays until T284, because the CI job `adapters` calls it. It
is the one adapter command that is not a Sync API client command.

*Decided on 2026-12-07 (T261) by the advisor, not confirmed by the product owner:* `adapters remove` is removed
(FR-043, FR-048, FR-071). Every adapter command is a Sync API client command (FR-048). The earlier notes below are kept as history.

*Changed on 2026-12-08 by the product owner:* `adapters remove` stays (FR-042, FR-043, FR-048, FR-071). See
"`infrahub-sync adapters remove`" below.

Revised on 2026-11-30 for one active version of each adapter ([spec.md](../spec.md), the two sessions of
2026-11-30). `adapters register`, `adapters move`, `configs move-adapter` and `configs version --adapter-version`
are removed. `adapters install`, `adapters activate`, `adapters history`, `adapters build-status`,
`adapters sources` and `adapters package-index` are new. There is no rollback command: `adapters activate` makes
any kept version active.

Changed on 2026-12-02 (second session of [spec.md](../spec.md)): `adapters package-index` is removed; the
deployment sets the package indexes, the proxy and the certificates of a build in the environment of the worker;
`adapters install DIRECTORY` and `adapters install --source` are refused in prebuilt-only mode; `whoami` prints
`source_builds`.

A command group, `infrahub-sync adapters`, in its own module as `cli_credentials.py` is. Every command is a Sync
API client command (FR-048). *Changed on 2026-12-07 (FR-048, FR-081): `build` ran the one build code of the worker
locally; it is removed.* *Changed on 2026-12-08 (final fixes): `build` stays until T284, because the CI job
`adapters` calls it.*

## `infrahub-sync adapters list`

```text
infrahub-sync adapters list [--name NAME] [--limit N] [--cursor CURSOR] [--json]
```

*Changed on 2026-12-07 (FR-016, FR-034, FR-095, FR-097):* the origin `from the Sync image`, the kinds `archive` and
`file`, the number of kept versions and the newer maintained version that a start added are removed.

One row for each adapter (FR-016):

- the name and the active version;
- who installed the active version: the account, or `start` for bootstrap and the migration;
- its source: the adapter source, the address, the tag or commit, the directory and the commit SHA;
- whether the active version supports this Sync version: `supported` or `not-supported`;
- the number of sync workers that have the active version ready (FR-095);
- a pending install or migration, with its cause (FR-097);
- the number of configurations whose source names the adapter.

The text of the pending-install column is not known (T267). *Decided on 2026-12-07 (T267), not confirmed by the
product owner:* a row with a pending install ends with `pending <install|migration> <version>: <cause>`. *Decided on 2026-12-07 (T251), not confirmed by the
product owner:* the readiness column is `ready on <n> workers`, after the support column.

- When the deployment has no adapter, the command prints `no adapter is installed` on standard error and exits 0.
- The command prints one page. When more adapters follow, it prints
  `more adapters: rerun with --cursor <cursor>` on standard error.
- `--json` prints the answer of the Sync API.
- Safe (decision 7).

## `infrahub-sync adapters show`

```text
infrahub-sync adapters show NAME [VERSION] [--declaration] [--json]
```

*Changed on 2026-12-07 (FR-016, FR-095, FR-097, FR-099):* kept versions, the newer maintained version and the
origin `file under a reserved name` are removed.

- Without `VERSION`: the adapter page (`GET /api/adapters/{name}`):
    - the active version, who installed it (the account or `start`) and its source: the adapter source, the
      address, the tag or commit, the directory and the commit SHA;
    - for each version, the number of sync workers that have it ready (FR-095);
    - a pending install or migration, with its cause (FR-097);
    - the configurations that are not valid with the active version.
- With `VERSION`: the fields of that version, whether it is active, and with `--declaration` the declaration as
  JSON, after the fields. Whether it shows that the expiry task removed the stored source (FR-096) is not known.
  *Recorded on 2026-12-07 (T262, chunk 10):* the decision added no field. The existing `state` field shows
  `removed` once the expiry task removed the stored source, and each `version` line of the adapter shows `removed`
  in place of `kept`.
- The field names for a pending install are not known (T267). *Decided on 2026-12-07 (T267), not confirmed by the
  product owner:* the field `pending_install: <install|migration> <version> (<tag>, <commit>): <cause>` after
  `configurations`, only when there is one. *Decided on 2026-12-07 (T251), not confirmed by the
  product owner:* the field `ready_workers` after `supports_this_sync_version`, and each `version` line ends with
  `ready on <n> workers`. With `VERSION`, the field `ready_workers` after `supports_this_sync_version`.
- `--json` prints the answer of the Sync API.
- Safe (decision 7).

## `infrahub-sync adapters history`

```text
infrahub-sync adapters history NAME [--limit N] [--cursor CURSOR] [--json]
```

*Changed on 2026-12-07 (FR-057, record 0068):* the activation, the `file` and `image` sources and the source
`file under a reserved name` are removed.

One row for each install by an account, by bootstrap or by the migration, newest first (FR-057):

- the time, the version and the version before;
- the actor: the account, or `start` for bootstrap and the migration;
- the adapter source, its address, the tag or commit of the request, the directory, the commit SHA and the
  checksum;
- the number of configurations that were not valid, and the reason.

*Changed on 2026-12-08 by the product owner:* the reason is optional. An entry without a reason shows an empty
column.

The row showed whether the file was still kept. Whether it shows that the expiry task removed the stored source
(FR-096) is not known. *Recorded on 2026-12-07 (T262, chunk 10):* the existing column shows `removed` once the
expiry task removed the stored source of the version of the entry. Safe.

## `infrahub-sync adapters install`

```text
infrahub-sync adapters install --source NAME --ref REFERENCE --directory PATH [--reason TEXT] [--check] [--yes]
                               [--idempotency-key KEY] [--json]
```

*Changed on 2026-12-08 by the product owner:* the reason is optional. Without `--reason`, the command sends the
reason as `null`, never a default text. A reason that is given keeps its checks: 1 to 512 printable characters, with
no space at either end, and no secret or token prefix.

*Changed on 2026-12-07 (FR-060, FR-061, FR-062, FR-063, FR-020, FR-099):* `DIRECTORY`, `--file`,
`--allow-reserved-name` and `--no-wait` are removed, with prebuilt-only mode and the build job that the command
waited for. `--directory` is required.

- `--source` names an adapter source (`adapters sources`), `--ref` a tag or a full commit SHA, and `--directory` the
  directory of the repository that holds the adapter (FR-061). The command sends them to
  `POST /api/adapters/install/adapter-source`. It never reads or sends a token (FR-069).
- A missing `--source`, `--ref` or `--directory` exits 2 with no request sent. A reference or a directory outside
  the rules of the route exits with no request sent.
- The Sync API fetches the source from Git during the request, checks it and stores it (FR-062, FR-091). The
  command waits for the answer of that one request and prints its result. No job is created.
- The result: the name, the version, the checksum of the stored source, the SHA-256 of the lock, the commit SHA,
  the version that was active before, and the warning of FR-053:
    - one line for each configuration that is not valid with the new version, with its versions and the schedules
      that name them;
    - one `finding: version N: CODE: LOCATION` line for each finding, at most twenty for a configuration;
    - the counts.

  For `adapter-version-not-validated`, the hint names `configs version` and `schedules change`.
- An install of a name and version that exists with the same checksum makes that version active again, and stores
  its source again when the source was removed. Another checksum exits 1 with `adapter-version-exists`
  (FR-014).
- Exit 0 when the version became active, also when configurations are not valid: the warning is printed on
  standard error too. Exit 1 when the install was refused; the command prints the code and the message of the
  cause. On `adapter-source-local-path` the message names the dependency (FR-075).
- `--check` (FR-055): whether it stays is not known, and so is whether it fetches the whole source and runs every
  check of FR-015. When it stays, it prints the same warning, changes no active version, and stores no version,
  no source and no history entry.
- Without `--yes` and without `--check`, the command asks for confirmation. When standard input is not a
  terminal, it sends no request and exits 2, as `credentials delete` does.
- Without `--idempotency-key`, the command makes a new key for each run and prints it before the request.
- Administrator level required (`manage-adapters`, FR-017). Human approval required; with `--check`, safe
  (FR-071).
- The command by which an administrator starts the install of the version that the list of maintained adapters
  names, after a start could not install it (FR-097), is not known.

History, before 2026-12-07: the command also took an adapter project directory, which it packed into a source
archive, and a prebuilt adapter file with `--file` and `--allow-reserved-name`. For an adapter source it printed the
identifier of a build job and waited for it, or exited at once with `--no-wait`.

## `infrahub-sync adapters build-status` (removed)

*Removed on 2026-12-07 (FR-062, FR-099, record 0067): an install uses no build job, and the install command prints
its result in the same request.*

```text
infrahub-sync adapters build-status BUILD_JOB_ID [--wait] [--json]
```

Prints the state of a build job and, once it has one, the result of its install, in the form of
`adapters install`. With `--wait` it waits as `adapters install` does. Safe.

## `infrahub-sync adapters activate` (removed)

*Removed on 2026-12-07 (FR-056, FR-099, record 0068): the active version is the version installed most recently. An
administrator goes back to an earlier version by installing its tag.*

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

*Changed on 2026-12-08 by the product owner:* the command stays. *Decided on 2026-12-07 (T261) by the advisor:* it
was removed; chunk 10 removed it in `37338b2d8`, and it is restored.

```text
infrahub-sync adapters remove NAME VERSION [--reason TEXT] [--yes] [--idempotency-key KEY]
```

*Changed on 2026-12-08 by the product owner:* the reason is optional. Without `--reason`, the command sends no
`reason` query parameter, and the event of the removal records no reason. A reason that is given keeps its checks.

- Removes any version that is not the active version (FR-042). The Sync API removes the stored source and marks the
  version `removed` with the account, as the expiry task does. The record of the version, its history entries and
  the run records stay (FR-044).
- A saved plan that is not applied, or a run that is not finished, does not stop the removal. A later `verify`,
  `apply` or `runs resume` of a plan of that version is refused with `adapter-version-removed`, and prints a `hint:`
  line that says to create and review a new plan with `infrahub-sync plan`. A stage that runs at that moment
  finishes.
- Without `--yes`, the command asks for confirmation. When standard input is not a terminal, it sends no request
  and exits 2.
- Prints the idempotency key before the request, then the name, the version, the state and the checksum.
- On `adapter-version-active`, prints that the active version cannot be removed and names `adapters install`, and
  exits 1 (FR-043).
- Administrator level required. Human approval required. An install of the same source stores it again.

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
- `delete` asks for confirmation without `--yes`. *Changed on 2026-12-07 (FR-072):* it was refused with
  `adapter-source-in-use` while a build job of the adapter source was `waiting` or `building`; there is no build
  job. Whether a deletion is refused while an active version or the list of maintained adapters names the adapter
  source is not known. *Decided on 2026-12-07 (T270), not confirmed by the product owner:* it is not refused; the
  versions installed from the adapter source keep running from their stored sources.
- The token is used only by the Sync API, in the `git` processes that fetch from that adapter source during an
  install (FR-069).
- Bootstrap creates the adapter source of `https://github.com/opsmill/infrahub-sync-adapters` on a new deployment
  (FR-031). The name that bootstrap gives it is not known. *Decided on 2026-12-07 (T266), not confirmed by the
  product owner:* a start finds the adapter source by its normalized address, or creates it with the name
  `opsmill`. When `opsmill` names another address, the install stays pending with `adapter-source-exists`.
- Administrator level required. In `AGENTS.md`, the commands that change need human approval, and `list` and
  `show` are safe (third session of 2026-11-30).

## `infrahub-sync adapters package-index` (removed)

Removed on 2026-12-02 (second session of [spec.md](../spec.md), FR-068): `show`, `set`, `add-index` and
`remove-index`, with their labels in `AGENTS.md`. The command group no longer exists, so Typer answers it as an
unknown command. The deployment names the package indexes in the environment of each worker (see "Environment of
the deployment"); for example, `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS=https://jawah.github.io/urllib3.future/isolation/simple/`
lets a worker build `ipfabricsync` from source, and the version of the image runs without it (FR-082).
*Changed on 2026-12-07 (FR-066, FR-082):* the build worker and its settings are removed, and the image carries no
adapter. How a sync worker reads the index that the lock of `ipfabricsync` names is not known.

## `infrahub-sync adapters build` (stays until T284)

*Removed on 2026-12-07 (FR-045, FR-046, FR-099, record 0067): there is no adapter file and no build process. The text
below is kept as history.* *Changed on 2026-12-08 (final fixes): the command stays until T284, because the CI job
`adapters` calls it. It runs the build code of `infrahub_sync/adapter_files/build.py` and needs no Sync API.*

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

- `runs show` prints, for each adapter that the run loaded, the Infrahub adapter included, the adapter name, the
  version, the commit SHA and the SHA-256 of the lock (FR-023). *Changed on 2026-12-07: it printed the checksum of
  an adapter file, and the Infrahub adapter was not recorded.* The line names are not known.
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
  schedule. An install, by an account or by the migration, does not start a stopped schedule again (FR-041a).
    - For a cause of the repair list (contracts/http-api.md), `schedules show` prints the lines
      `waiting_for_adapter_action` (the name of the configuration, or its identifier when the package has no
      name), `adapter_action_adapter`, `adapter_action_reason` and `adapter_action_refused_run_id`. The hint on
      standard error names `runs show <run>` and `adapters install`. *Changed on 2026-12-07 (FR-026c): it also
      named `adapters activate`, which is removed.*
    - For any other cause, `schedules show` prints `refused_for_adapter`, `adapter_refusal_adapter`,
      `adapter_refusal_reason` and `adapter_refusal_run_id`; the hint names only `runs show <run>`. For
      `adapter-version-not-validated` the hint also names `configs version` and `schedules change`.
- `configs convert` reads the declaration of the named adapter from the Sync API. *Changed on 2026-12-07 (FR-099,
  T220):* `--adapter-file FILE` is removed with the adapter file; the CLI refuses it as an unknown option (exit 2).
  The advisor decided this during the unattended run; the product owner has not confirmed it.
- `whoami` prints no `source_builds` line. *Removed on 2026-12-07 (FR-068b, FR-099): it printed `source_builds: true`
  or `source_builds: false` from `GET /api/me`.* A site that allows no install gives no account the
  `manage-adapters` permission (FR-017).
- `AGENTS.md` labels `adapters install` and `adapters sources create`, `set-token` and `delete` as needing human
  approval, and `adapters install --check`, `adapters list`, `adapters show`, `adapters history` and
  `adapters sources list` as safe (FR-071). The labels of `adapters activate` and
  `adapters build-status` go. `adapters build` stays until T284 (changed on 2026-12-08, final fixes).

## Development tasks

*Changed on 2026-12-07 (FR-048a, FR-083, FR-099; handoff-2026-12-05.md, "Other surfaces that the change touches"):*

- The maintained adapters are not published to a package index, so `invoke adapters.publish-local`, the
  `package-index` service of the development stack and `invoke adapters.build-all` go.
- A workflow of `opsmill/infrahub-sync-adapters` writes the lock of the maintained adapters (FR-048a, FR-098), in
  place of `invoke adapters.lock`. The sources do not say whether `invoke adapters.lock` stays in this repository.
- What the development stack needs to install adapters from Git is not known (FR-083). *Recorded on 2026-12-08
  (chunk 12, T285 and T287):* the `preview` and `demo` presets start the service `git-server` (Compose profile
  `git-server`), which runs `development/git_server.py` with the Python and `git` of the Sync image and serves
  `development/git-server/repositories/infrahub-sync.git` read-only over HTTPS, at
  `https://git-server:8443/infrahub-sync.git` on the network of the stack and on `127.0.0.1:${GIT_SERVER_PORT:-8443}`.
  Before the containers start, `tasks/git_server.py` writes that bare repository, whose branch `main` holds one commit
  of the `adapters/` tree of the checkout with a fixed author and date, and the certificate of `git-server` and
  `localhost`, signed by the development certificate authority; the tasks set `INFRAHUB_SYNC_CA_CERTIFICATES` to
  `development/git-server/ca-certificates/`. `invoke dev.demo` creates the adapter source `development-stack` with no
  token when it does not exist, installs `adapters/netbox` at that commit, then runs `infrahub-sync demo prepare
  netbox`, which installs nothing. The `package-index` and `package-index-server` services are removed;
  `invoke adapters.publish-local` stays until T284. Nothing was run against a Docker daemon.

The text below describes the development tasks before 2026-12-07.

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

### Settings of the Sync API and the sync workers in the Git-only model

*Changed on 2026-12-07 (FR-030a, FR-068, FR-068a, FR-068c, FR-073, FR-073a, FR-099; records 0067 and 0070).* The
deployment sets these values, and the service reads them when it starts. Sync stores none of them. A change takes
effect when the service starts again, with no image rebuild.

- The package index: the Sync API and each sync worker read the same settings (FR-068):
    - the index address, `INFRAHUB_SYNC_RUNTIME_INDEX_URL`;
    - the additional indexes; the name of this setting is not known;
    - an optional netrc file, mounted from a secret on `sync-worker` and on the Sync API, for an index that needs a
      user name and a password; the name of this setting is not known. Any installed adapter can read that file.

  The documented default is a public index, or a mirror or a proxy that authenticates by network.
- The proxy: each of `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY`, `https_proxy`, `http_proxy` and `no_proxy` that the
  environment sets is copied, with the same name and value, into the environment of each `uv` process of the Sync
  API and of the sync workers, and of each `git` process of the Sync API (FR-073a).
- The certificates: the files of `INFRAHUB_SYNC_CA_CERTIFICATES`, read from `INFRAHUB_SYNC_CA_DIRECTORY`, are given
  to `uv` as `SSL_CERT_FILE` and to `git` as `GIT_SSL_CAINFO` (FR-073a).
- The volume of installed versions: each sync worker keeps its installed versions and the `uv` cache on one disk
  volume that allows the execution of compiled libraries, a named volume in the release Compose file and an
  `emptyDir` or a persistent volume in Kubernetes. It replaces the `tmpfs` mount of 512 MiB (FR-030a). Whether the
  setting of that directory keeps the name `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` is not known.
- The size limit of a stored source (FR-091): its name and its default are not known.
- The interval at which the Sync API tries again an install that a start could not make (FR-097) is not known.

Removed on 2026-12-07:

- `INFRAHUB_SYNC_SOURCE_BUILDS` (FR-068a);
- `INFRAHUB_SYNC_BUILD_INDEX_URL`, `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` and `INFRAHUB_SYNC_BUILD_NETRC_FILE`, with
  the build worker; an operator who set them for the build worker sets the package index settings above on the
  sync workers and on the Sync API instead (FR-068c, record 0067);
- `INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS` and `INFRAHUB_SYNC_BUILD_WORK_POOL` (FR-099; handoff-2026-12-05.md, "Other
  surfaces that the change touches");
- the refusal of a sync worker whose environment sets a build network setting.

The sources do not say which of `INFRAHUB_SYNC_ADAPTER_FILE_MAX_BYTES`, `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES`,
`INFRAHUB_SYNC_ADAPTER_MAX_MEMBERS` and `INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES` stay. They describe an adapter file,
its unpacked copy and a source archive, which are removed. Whether a limit on the size of the volume stays is not
known (FR-030c). T220 did not decide this part. *Changed on 2026-12-07 (T222):*

- `INFRAHUB_SYNC_ADAPTER_CACHE_MAX_BYTES` is removed: its only reader was the cache of adapter files on a worker,
  which is removed with the adapter file.
- The three other limits of an adapter file stay for now, because the build job (until step 27) and the check of
  the directory of an installed version still read them.

*Decided on 2026-12-07 (T258), not confirmed by the product owner:* `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES` stays,
and no active version is removed to meet it. *Recorded on 2026-12-07 (chunk 9):* the setting is the limit on the
unpacked size of one version. It no longer bounds the total of the installed directories: a sync worker removes the
directory of a version only when the version is no longer active and no running stage leases it (FR-030c). The `uv`
cache is not pruned.

### Settings before 2026-12-07

The table and the text below describe the settings of the model of 2026-12-02, with the build worker.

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
