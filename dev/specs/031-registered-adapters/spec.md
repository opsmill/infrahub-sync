# Feature Specification: Maintained adapters are registered, not built into Sync

**Feature Branch**: `031-registered-adapters`

**Created**: 2026-11-24

**Revised**: 2026-11-30, for the adapter model that the product owner decided on 2026-11-29 and 2026-11-30
(section "Clarifications", session 2026-11-30); 2026-12-02, for source builds as deployment configuration
(section "Clarifications", second session of 2026-12-02); 2026-12-07, for adapters installed from Git with no
build worker and no adapter file (sessions of 2026-12-05 and 2026-12-07); the user stories, requirements and success
criteria were rewritten for them on 2026-12-07, as
[`requirements-map-2026-12-07.md`](./requirements-map-2026-12-07.md) lists

**Status**: Draft

**Input**: The idea brief "Maintained adapters are registered, not built into Sync", grilled with the product owner
on 2026-11-24. It is the first of three specifications for
[INFP-654](https://opsmill.atlassian.net/browse/INFP-654) (epic
[SYNC-283](https://opsmill.atlassian.net/browse/SYNC-283), release "Sync - 3.0"). The brief started from
[issue #444](https://github.com/opsmill/infrahub-sync/issues/444) and
[pull request #445](https://github.com/opsmill/infrahub-sync/pull/445), which a partner opened. The brief is
compared with this specification in [`alignment-check.md`](./alignment-check.md). That comparison was written
for the model of 2026-11-24, with configurations moved one by one; it was not written again for the revision of
2026-11-30.

## Background

A team that runs Sync reads its sources through adapters. Before this specification every adapter that OpsMill
maintains was part of the Sync package and of the Sync image:

- A registered configuration package had to name an adapter that has an entry in one fixed table,
  `BUILTIN_ADAPTER_CAPABILITIES` in `infrahub_sync/configuration/capabilities.py`. The table had nine entries:
  the Infrahub adapter and eight source adapters. A package that named any other adapter was refused at
  registration with `missing-adapter`
  ([adding an adapter, "The current boundary"](../../../docs/docs/development/guides/adding-an-adapter.md)).
- Two more source adapters were in `infrahub_sync/adapters/`, `webex` and `msgraphsync`. They had no entry in
  the table, so no registered package could use them.
- An adapter fix reached a team only with a new Sync image, because the adapter code and its vendor client were
  installed in that image.
- The image installed the vendor clients `pynetbox` and `pynautobot`. It did not install `ipfabric` or
  `slurpit-sdk`, so the IP Fabric and Slurp'it adapters could not load
  ([SYNC-108](https://opsmill.atlassian.net/browse/SYNC-108), named in the comment on INFP-654).
- A registered package that named a built-in adapter could select another adapter class through
  `source.adapter`. Registration then checked one adapter and the worker ran another
  ([SYNC-193](https://opsmill.atlassian.net/browse/SYNC-193)).

INFP-654 asks for a documented adapter contract, versioned capability profiles checked at validation and at run
start, and a conformance suite. Its use cases are a team that needs a source with no maintained adapter, and a
team that needs to change how a maintained adapter connects or maps data.

The partner that maintains [forward-infrahub](https://github.com/forwardnetworks/forward-infrahub) asked in
issue #444 for a way to declare the capabilities of an adapter that is installed next to Sync, and proposed one in pull
request #445: a second entry point group that returns the declaration from a Python function.

The product owner decided on 2026-11-24 to reach that goal in another order:

1. The adapters that OpsMill maintains leave the Sync package first. Each becomes its own distribution with its
   own version, and an administrator installs it through the Sync API. This specification.
2. A deployment builds an adapter from its source: a source archive or a Git repository. This was planned as
   specification 2. On 2026-11-30 the product owner decided that it is part of this specification, delivered in
   the same branch and the same pull request (session 2026-11-30, decision G).
3. A conformance suite follows. Specification 3, after 3.0.

The reason for this order: OpsMill becomes the first user of the route with ten real adapters, so the contract is
corrected before a partner depends on it.

### Terms used in this specification

Changed on 2026-12-07 for the sessions of 2026-12-05 and 2026-12-07. A term that the new model removes keeps its
entry with a note, because earlier sessions use it.

- **Maintained adapter**: an adapter that OpsMill releases. There are ten source adapters: `aci`, `genericrestapi`,
  `ipfabricsync`, `msgraphsync`, `nautobot`, `netbox`, `peeringmanager`, `prometheus`, `slurpitsync`, `webex`. The
  Infrahub adapter is maintained too. *Changed on 2026-12-07: since 2026-11-30 `genericrestapi` was part of the Sync
  package and the other nine were adapter files. All of them, the Infrahub adapter included, are now projects of
  `opsmill/infrahub-sync-adapters`.*
- **Adapter project**: the source of one adapter: the declaration `infrahub-sync-adapter.json` and the package of
  the adapter, with a `uv.lock`. The maintained adapter projects are under `adapters/<name>/` of
  `opsmill/infrahub-sync-adapters`, which becomes one uv workspace with one root `uv.lock`. *Changed on 2026-12-07:
  they were under `adapters/<name>/` of this repository, each with its own `uv.lock`.*
- **Adapter file**: *Removed on 2026-12-07 (decision 2 of 2026-12-05).* The one zip file that held one version of
  one adapter, with its libraries.
- **Stored source**: the source of one adapter version, fetched from Git once by the Sync API and stored in
  PostgreSQL: the adapter directory, the root `pyproject.toml` and `uv.lock` of the workspace, and the workspace
  members that the adapter uses. *New on 2026-12-07.*
- **Adapter version**: one version of one adapter that Sync knows, by the adapter name and its version, with one
  stored source checksum. *Changed on 2026-12-07: it was one adapter file.*
- **Active version**: the one adapter version of an adapter that every run of every configuration that names
  the adapter loads: the version installed most recently. *Changed on 2026-12-07.*
- **Kept version**: *Removed on 2026-12-07 (decision 7 of 2026-12-05).* An adapter version whose file was still in
  the object store, so that an activation could make it active again.
- **Install**: the action, by an administrator, by bootstrap or by the migration, that fetches an adapter version
  from an adapter source at a tag or a full commit and in a directory, stores its source, and makes it the active
  version. *Changed on 2026-12-07: an install could take a source archive or a prebuilt adapter file.*
- **Activate**: *Removed on 2026-12-07 (decision 7 of 2026-12-05).* The action that made a kept version the active
  version. An administrator now installs the tag of an earlier version.
- **Adapter source**: a Git repository that an administrator records once, with a name, an HTTPS address and an
  optional access token. An install names an adapter source and a tag or commit, never a token. Bootstrap records
  `opsmill/infrahub-sync-adapters`. *Changed on 2026-12-07: a build request named it.*
- **History**: the list of the installs of an adapter, by an account, by bootstrap or by the migration, kept after
  the stored source is removed. *Changed on 2026-12-07: it listed activations too.*
- **Pre-heat**: the install of every active version by a sync worker, and of the Infrahub adapter by the Sync API,
  before a run needs it. *New on 2026-12-07.*
- **Migration**: the install, at a start, of the version that the list of maintained adapters names, for a
  maintained adapter whose active version cannot run under the new Sync release. *New on 2026-12-07.*
- **List of maintained adapters**: a data file of the Sync Python package that gives, for each maintained adapter,
  the name, the repository address, the directory, the tag and the full commit SHA. *New on 2026-12-07.*
- **Build job**: *Removed on 2026-12-07 (decision 1 of 2026-12-05).* The work of a worker that built an adapter
  file, with the states `waiting`, `building`, `built` and `failed`.
- **Build worker**: *Removed on 2026-12-07 (decision 1 of 2026-12-05).* A worker service of its own that ran only
  build jobs and held the index settings of a build.
- **Capability declaration**: the data, in the directory of the adapter, that states what the adapter accepts and
  supports. Sync reads it without running adapter code. *Changed on 2026-12-07: it was inside the adapter file.*
- **Provided libraries**: the third-party libraries and versions that every run already has, because Sync itself
  uses them.
- **Build network settings**: *Removed on 2026-12-07 (decision 8 of 2026-12-05).* The settings of the build worker
  that named the package indexes of a build, their passwords, the proxy and the certificates. Sync workers read
  their own package index setting (FR-068).
- **Prebuilt-only mode**: *Removed on 2026-12-07 (answer to question 9).* A deployment whose Sync API set
  `INFRAHUB_SYNC_SOURCE_BUILDS=false`.
- **Reserved name**: *Removed on 2026-12-07 (decision 8 of 2026-12-05).* The name of an adapter that the Sync image
  carried.
- **OpsMill repository**: `https://github.com/opsmill/infrahub-sync-adapters`, the repository of the maintained
  adapters. *Changed on 2026-12-07: it was `https://github.com/opsmill/infrahub-sync`.*

## Clarifications

### Session 2026-11-24 (grilling of the idea brief, decided by the product owner)

- The maintained adapters stay in this repository, each as its own distribution with its own version. They do not
  move to separate repositories. *Replaced on 2026-12-05: they live in `opsmill/infrahub-sync-adapters`.*
- The Infrahub adapter stays in the Sync package. It declares its capabilities through the same route as the
  others. *Replaced on 2026-12-07: the Infrahub adapter becomes a project of `opsmill/infrahub-sync-adapters`,
  installed by bootstrap.*
- An adapter is registered and updated through the Sync API. A custom image and a mounted volume were both
  rejected: an adapter release must not need a Sync release, and a Sync release must not need an adapter release.
- The vendor clients leave the dependencies of the Sync package and become part of the adapter file.
- Isolation is one process for each run. A stronger isolation, with the adapter in its own process and its own
  complete set of libraries, was rejected for this specification.
- A new deployment has the maintained adapters registered already. An administrator can remove them or register a
  newer version. *Replaced on 2026-12-07: a new deployment has only the Infrahub adapter, installed by bootstrap.*
- Sync refuses the removal of an adapter version while a configuration can still run with it. *Replaced on
  2026-11-30: the active version cannot be removed (decision B).*
- A newer adapter version reaches configurations only through an explicit move, started from the adapter or from
  one configuration. Automatic use of the newest version was rejected. *Replaced on 2026-11-30: an install makes
  the new version active for every configuration (decision A).*
- Only an administrator registers, removes or moves an adapter. OpsMill signs the files it releases and Sync
  verifies the signature. A deployment setting, off by default, allows files without that signature. *The
  signature and the setting are replaced on 2026-11-30 (decision F).*
- The first capability declaration holds the fields that Sync checks today, as data, plus the adapter version, the
  supported Sync versions and a format version. An adapter brings no check code.
- The CLI always needs the Sync API. There is one way to deliver an adapter, the adapter file. *The adapter file is
  replaced on 2026-12-05: an adapter is installed from Git.* Sync does not
  support an adapter installed next to it in a deployment.
- `webex` and `msgraphsync` stay maintained adapters.
- `ipfabricsync` and `slurpitsync` keep their names.
- A registered package can no longer select another adapter class through `source.adapter`. The product owner,
  who decides in place of the person named in SYNC-193, chose the refusal.
- The Peering Manager destination is a 3.0 item of its own. In this specification every registered adapter is a
  source. *Replaced on 2026-12-07: the Infrahub adapter, the destination, is installed from Git too.*
- Pull request #445 is not merged, and its entry point group is not the mechanism.

### Session 2026-11-24 (decided during specification, from the code and the brief)

- **A configuration uses one adapter version, and a move changes which one.** *Replaced on 2026-11-30 by
  decision A: a configuration names an adapter, and every run loads the active version.*
- **Sync records each adapter version that a configuration version was validated with.** A run reads the source
  only when its configuration version was validated with the adapter version that it loads. When no such
  validation is recorded, the run validates first: this happens for an earlier configuration version that a
  person starts by hand, or that a schedule was changed to name. Without this rule such a run could not start
  and no command could repair it. *Kept on 2026-11-30, with "the adapter version that it loads" being the active
  version.*
- **A move validates every configuration version that can run without a person choosing it**: the latest one,
  and each one that a schedule that is not deleted names ([spec 021](../archive/021-scheduled-runs/spec.md)).
  *Kept on 2026-11-30 for an install and an activation, which validate the same configuration versions; they no
  longer wait for every validation to pass (decision A).*
- **"A configuration can still run with it"**: *removed on 2026-11-30 with the per-configuration adapter
  version.*
- **A new configuration version can name the adapter version to use.** *Removed on 2026-11-30 with the
  per-configuration adapter version.*
- **What "validated" means for an adapter version**: the findings that registration computes from the package
  and the declaration, and the check that each stored credential the package names fits the credential
  settings of the declaration. It does not include the read of the destination schema.
- **A name that OpsMill reserves.** *Removed on 2026-11-30: no adapter name is reserved (decision F).*
- **Existing deployments of the alpha releases.** *Replaced on 2026-11-30: the first start with this release
  installs and activates the version that the image carries, validated and warned as an install is
  (decision E).*
- **The declaration holds every per-adapter table of the Sync package**, not only the fields the brief lists:
  the mapping of credential settings to stored credential fields, and two small tables of hints (research R2).

### Session 2026-11-26 (decided by the product owner, from the results of the quickstart)

- **The worker has one directory that allows loading compiled code.** An adapter file that carries compiled
  libraries, such as `ipfabricsync` and `msgraphsync`, cannot load from a mount with the option `noexec`
  (research R23). The three writable mounts of the release Compose file have that option, because it is the
  Docker default for a `tmpfs` mount, so every plan of those two adapters was refused with
  `adapter-unpack-dir-noexec`. The decision has four parts:
    - The release Compose file gives the worker, and no other service, one more `tmpfs` mount with the option
      `exec` and a size limit, and sets `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` to it. The three existing mounts
      stay as they are.
    - The Helm chart gets the same directory as one `emptyDir` with a size limit, and one end-to-end test that
      loads an adapter file with compiled code. This is a follow-up on pull request 129 of
      `opsmill/infrahub-helm`, outside this specification.
    - Sync checks the mount before it unpacks the file, and the message of the refusal names the setting to
      change.
    - A git repository as the source of an adapter is for later, as an input to specification 2. *Replaced on
      2026-11-30: a Git reference is a source of an install in this specification (decisions C and J).*
- **The loading time is measured before the loading step changes.** The worker logs, for each run, the time
  to read, hash, unpack and import the adapter file. If the unpack takes the largest part, the worker keeps a
  verified unpacked copy in the unpack directory, named by the checksum of the adapter file, which the process
  of a run, which executes adapter code, cannot write. The mechanism that keeps the process of a run from
  writing it is not chosen. If no mechanism holds, the worker hashes the unpacked copy before each run. If the
  import takes the largest part, the verified copy does not help, and the product owner decides again with
  the numbers. SC-008 is unchanged. The unpack took the largest part (T106). No mechanism holds while the
  worker and the process of a run are the same user (research R24), so the worker verifies the copy against
  the adapter file before each run that uses it (T109).
- **A run refused for its adapter does not stop its schedule.** Such a run does not count toward the failed
  runs that stop a schedule ([spec 021](../archive/021-scheduled-runs/spec.md), FR-032). It still appears in
  the run list with its reason. While its runs are refused for this reason, the schedule shows it, with the
  name of the configuration. A move does not start a stopped schedule again: starting it is an action of the
  administrator. *On 2026-11-30 "move" reads "install or activation" (decision 2 of the session 2026-11-30).*

### Session 2026-11-29 (decided by the product owner)

- **The direct Prefect flow is retired.** Nobody runs a source adapter through Prefect without the Sync API.
  An adapter is registered first, and a run finds it in the registry. The direct Prefect flow
  (`infrahub_sync/orchestration/`, `python -m infrahub_sync.orchestration.serve`) finds its adapters by name
  through the plugin loader and loads no registered adapter file, so it is a leftover of the time before this
  specification. It is retired in two steps:
    - Step 1, in this specification. A request to the direct flow is refused before any adapter code is
      looked for. The message says that the direct flow is retired and names the route that replaces it: a
      registered run through the Sync API (`infrahub-sync plan`). The documentation says the same. The
      integration tests that applied a saved plan from NetBox in the test process get their plan another
      way.
    - Step 2, in a later pull request. The package `infrahub_sync/orchestration/`, its reference page, its
      example and its tests are removed.
- **Python 3.10 is not supported overall.** Step 2 removes the Python 3.10 profile. Until then the Python 3.10
  checks and the CI stay as they are.

No entry of "Open Questions" was about the direct flow, so none is closed.

### Session 2026-11-30 (decided by the product owner)

The product owner decided a new adapter model on 2026-11-30 (A to K), and confirmed on 2026-11-30 the
decisions of 2026-11-29 that stay (1 to 8). "Accepted the recommendation" means that the product owner accepted
the proposal as it was written for the decision.

The adapter model:

- **A. One active version per adapter.** A configuration names an adapter (its source names it), not an
  adapter version, and every run loads the active version. An install validates every configuration that uses
  the adapter and each configuration version that a schedule that is not deleted names, succeeds, and warns: it
  lists each configuration that is not valid with the new version, with its findings. Runs of those
  configurations are refused with `adapter-version-not-validated` until a fixed configuration version is
  registered; that refusal writes nothing and does not count toward stopping a schedule. `--check` shows the
  same list and stores nothing. A rollback makes an earlier kept version active again for every configuration,
  validated and warned the same way. (Decided by the product owner.)
- **B. History and kept files.** Each install and rollback is recorded with the version, the checksum, who,
  when, the reason and the source. The files of the last five versions of each adapter stay in the object store;
  an administrator can remove a kept version that is not active; older versions are removed automatically;
  history entries stay after a file is removed. A rollback makes a kept file active again without a build. Each
  run still records the adapter name, version and checksum it loaded. (Decided by the product owner.)
- **C. Source.** First an upload of a source archive (`infrahub-sync adapters install ./dir`; the CLI packs
  `pyproject.toml`, `uv.lock` and the package code), then a Git reference (a repository address and a tag or a
  commit; the history records the commit SHA). A project without `uv.lock` is refused. The Sync API stores the
  source and never builds; a worker builds it as a build job with states (`waiting`, `building`, `built`,
  `failed`); `adapters install` waits for the result and prints it. A prebuilt adapter file stays accepted,
  through the same install, validation and history, for sites with no network and for adapters with compiled
  code of their own. (Decided by the product owner.) *Changed by the fourth session: a prebuilt file is only for
  sites with no network.*
- **D. No code of the adapter project runs during a build.** Libraries come only as wheels checked against the
  SHA-256 values of `uv.lock`, from the package index of the deployment (I); a library published only as source
  is refused; a project cannot add an index or a file location. The adapter's own code is copied as files from
  the package that the declaration names; the build backend of `pyproject.toml` never runs; an adapter with
  compiled code of its own must be installed as a prebuilt file. The build process gets an empty environment
  (no settings, secrets or credentials), reaches only the package index, and its time limit ends every process
  it started. The build imports nothing: the first import happens in a run, through the loading checks that
  exist today. (Decided by the product owner.) *Changed by the fourth session: an adapter with compiled code of its
  own is not supported in 3.0.*
- **E. Start rule.** A start installs and activates the version that the Sync image carries when an adapter has
  no active version, or when the active version cannot run under this Sync release; it is validated and warned
  as in A, and recorded in the history as an action of the start. Otherwise the start adds the image's version
  as a kept version that is available, does not activate it, and the adapter list and the health check say that
  a newer maintained version is available. A start never adds again a version that an administrator removed.
  (Decided by the product owner.)
- **F. File signatures are removed from 3.0.** The adapter list and the adapter page show the origin of the
  active version: "from the Sync image", or "installed by an administrator" with its source. No adapter name is
  reserved. The signature check, the shipped key list, `INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS` and the
  signed-release tasks T087 to T093 go away. (Decided by the product owner.)
- **G. One feature.** The new model and specification 031 are one feature for v3, delivered in one branch and
  one pull request. The product owner's words: "031 and 032 are together, it's one big feature for v3 so keep
  together no in between". (Decided by the product owner.)
- **H. This specification is revised in place.** (Decided by the product owner.)
- **I. The package index of a build.** A worker setting names the package index of a build. The default is the
  public Python Package Index. A mirror's credentials come from a stored credential that a setting names, never
  from the setting value. The value `none` refuses source builds with a message that names the prebuilt adapter
  file. (Accepted the recommendation.)
- **J. The Git credential.** A Git reference uses HTTPS. A private repository's token comes from a stored
  credential that the install request names. The Sync API releases it to the worker for that build job only, as
  it releases run credentials. No answer, log or history entry holds it. A public repository needs none. SSH is
  not in 3.0. (Accepted the recommendation.)
- **K. No separate check before a Sync upgrade in 3.0.** The release notes name the maintained adapter versions
  of each image and the earlier versions that it no longer runs. A check is a possible later addition. This
  closes the open question on a check before an upgrade. (Accepted the recommendation.)

The decisions of 2026-11-29 that stay:

1. **The direct Prefect flow is retired** (session 2026-11-29). (Decided by the product owner.)
2. **No adapter refusal counts toward stopping a schedule.** The list of causes that the administrator's
   adapter action repairs (`ADAPTER_CAUSES_A_MOVE_REPAIRS` in `infrahub_sync/service/failure_cause.py`) stays,
   re-worded for an install and a rollback. This closes the open question on which refusals FR-026c leaves out
   of the count. (Accepted the recommendation.)
3. **Cause codes for the errors that had none.** A disk error on the unpack directory gets its own cause code,
   which is a condition of the deployment and not in the repair list. A stored declaration that cannot be read
   gets its own cause code, which is in the repair list. Store, database and internal Sync errors stay ordinary
   failures, and their failure record and run log hold the class of the error, not its message. (Accepted the
   recommendation.)
4. **No development setting for the image list.** `INFRAHUB_SYNC_DEV_IMAGE_ADAPTER_LIST` is removed. Bootstrap
   reads the one list at `/opt/infrahub-sync/image_adapters.json` in every image, and FR-032a says "the list
   that the image build wrote". (Accepted the recommendation.)
5. **The health check without sign-in.** `GET /api/health` without sign-in shows only the status and the counts
   of the `adapters` check; with sign-in it adds the names, the versions and the cause codes. (Accepted the
   recommendation.)
6. **Tests cannot write to a stack by mistake.** A bare `pytest` runs only offline tests (a marker expression in
   `addopts`), and the smoke tests skip when the container that publishes the API port belongs to another
   Compose project than the one that `invoke dev.smoke` names. (Accepted the recommendation.)
7. **Labels in `AGENTS.md`.** The install and the rollback need human approval; `install --check` is safe;
   `list` and `show` are safe; removing a kept version needs human approval. (Accepted the recommendation.)
8. **The Python versions of the adapter projects.** The ten adapter projects declare Python 3.11 to 3.13, and
   `invoke adapters.lock` holds each library that Sync provides at the version that Sync provides. (Accepted
   the recommendation.)

Open questions closed by this session: the signing key and its owner (F), the withdrawal of a signing key or of a
signed version (F), the adapter version that belongs to the configuration (A), a check of the adapter versions
before an upgrade (K), and the refusals that FR-026c leaves out of the count (decision 2).

### Session 2026-11-30, second (answers of the product owner to the questions of the revision)

Each answer was given by the product owner, one by one. "Accepted the default" means that the product owner
accepted, in one confirmation, the default that the question proposed, as it is written here.

- Q: May the tables that this branch created change before the first release? → A: Yes. The rule "no column is
  added to an existing table" covers the tables that a release or `feature/v3-develop` already holds. The
  signature columns and the table `configuration_adapters` are dropped. `stored_credentials` and the other
  tables of the base branch stay untouched. (Decided by the product owner.)
- Q: Where do the credentials of a build come from? → A: Stored credentials stay for syncs only, unchanged. A new
  object, the adapter source, holds a name, a Git address (HTTPS) and an optional access token; an administrator
  creates, lists and deletes it and changes its token (`adapters sources create`, `list`, `delete`, and a command
  that changes the token). A build request names an adapter source and a commit (and the optional directory),
  never a token. The token goes only to the address stored with it. The package index is a setting of the Sync
  API (below), with an address and an optional user name and password. The values of adapter sources and of the
  package index setting are encrypted with the key of stored credentials, and never appear in a response, CLI
  output, web page, log or record. This replaces decisions I and J on the stored credential for a mirror and for
  Git. Constitution principle VI gets a third exception, version 2.1.0 to 2.2.0 (a minor change): the Sync API
  MAY store the access values of an adapter source and of the package index setting, and releases them only to
  the `worker` account, only for a build job in progress, and only to the address stored with the value; the
  build does not pass a value to code of the project, does not write it into the environment, an image, a log or
  a record, and discards it after the build. The amendment goes into this branch with the first code that
  releases such a value. The tables are new, created on this branch. (Decided by the product owner.) *Changed on
  2026-12-02 (second session): the user names and passwords of the indexes leave the Sync API; the tokens of
  adapter sources stay (FR-049c).*
- Q: How does a source build get an adapter project that it requires? → A: A local path dependency is refused
  when a build request is sent, for a source archive and for an adapter source; the refusal names the dependency
  and says to publish it to the package index. `genericrestapi` returns to the Sync package, next to the
  Infrahub adapter, as a provided library; `webex` and `peeringmanager` import it from the Sync package and drop
  `infrahub-sync-genericrestapi`, in this branch. OpsMill publishes the maintained adapters to PyPI as
  `infrahub-sync-<name>` in the same release as the image, through a new release workflow in this branch; an
  administrator of the PyPI project must set up publishing for each package name. An author who extends a
  maintained adapter declares the published package as an ordinary dependency with a version range and
  subclasses it; the extended adapter carries its own name, for example `netbox-acme`. (Decided by the product
  owner.)
- Q: How does an administrator make a kept version active? → A: One action, `adapters activate <name> <version>`,
  with its endpoint, activates any kept version, earlier or newer, including the version that a start added.
  There is no separate rollback command. It validates every configuration that uses the adapter and every
  configuration version that a schedule names, succeeds and warns (decision A), supports `--check`, and is
  recorded in the history with the account. In `AGENTS.md`, `adapters activate` needs human approval and
  `adapters activate --check` is safe; this replaces the rollback label of decision 7. (Decided by the product
  owner.)
- Q: Is a public guide for adapter authors outside OpsMill part of 3.0? → A: Yes, separate from the developer
  guides: the layout of a project, the provided libraries and `adapters.lock`, building from an archive or an
  adapter source, the build states and failures, `activate` and `--check`, extending a maintained adapter from
  PyPI under a new name, and what the build refuses. The developer guides link to it. (Decided by the product
  owner.)
- Q: Are adapter names reserved? → A: The names of the adapters that the Sync image carries are reserved. An
  install from a source archive, an adapter source or a prebuilt file whose name matches one is refused. This
  changes decision F. (Accepted the default.)
- Q: Where is the package index named? → A: In a setting of the Sync API that an administrator changes through the
  CLI or the API: an address and an optional user name and password, encrypted. The default is the public Python
  Package Index. The value `none` refuses source builds and names the prebuilt file. The settings
  `INFRAHUB_SYNC_BUILD_PACKAGE_INDEX` and `INFRAHUB_SYNC_BUILD_PACKAGE_INDEX_CREDENTIAL` go away; the time limit
  and the source size settings stay. This changes decision I. (Accepted the default.) *Changed on 2026-12-02
  (second session): the package index is a setting of the worker again, set by the deployment, and the Sync API
  stores no user name and no password of an index.*
- Q: Does a Git reference name a directory? → A: It has an optional `directory` field. (Accepted the default.)
- Q: What do "the last five versions" count? → A: The five versions installed or added most recently, including
  those that a start added. The active version is always kept in addition, so at most six files are kept. The
  oldest is removed first. (Accepted the default.)
- Q: What does `--check` do for a source archive or an adapter source? → A: It reads the declaration and validates
  the configurations, runs no build, and says that the libraries were not checked. (Accepted the default.)
- Q: How does the build reach a mirror with no credential in its environment? → A: The worker downloads and checks
  the wheels in a separate step; the build process has no network and no credential. (Accepted the default.)
- Q: What happens to a build job whose worker disappears? → A: It ends `failed` with its own cause code; the
  administrator sends the install again; no other worker takes it. (Accepted the default.)
- Q: What does the release of one maintained adapter produce? → A: A Git tag in this repository and the PyPI
  package. Administrators install from an adapter source at that tag, or wait for the next image. (Accepted the
  default.)
- Q: Which platforms are supported? → A: Unchanged; the worker builds for its own platform. (Accepted the
  default.)
- Q: Does `config-uses-another-adapter` stay removed? → A: Yes; a new configuration version may name another
  adapter, and is validated at registration. (Accepted the default.)
- Q: Is the refusal of decision A per configuration or per configuration version? → A: Per configuration version;
  the hint names `configs version` and `schedules change`. (Accepted the default.)
- Q: Is `adapter-version-not-validated` in the repair list? → A: No, and it does not count toward stopping a
  schedule. (Accepted the default.)
- Q: An install of a known name and version with another checksum? → A: Refused with `adapter-version-exists`.
  (Accepted the default.)
- Q: Refuse or ignore what a project states about indexes? → A: `installer-arguments` is refused; `[tool.uv]` and
  `uv.toml` are ignored. `ipfabricsync` builds only through a mirror that holds `urllib3-future`, or as a prebuilt
  file; the author guide says so. (Accepted the default.)
- Q: What does "reaches only the package index" mean? → A: Only the download step of the worker reaches the
  network: the index and the file addresses that it returns. Limiting the network of the deployment is the job of
  the operator, and the operator documentation says so. (Accepted the default.)
- Q: May a start decide which code runs? → A: Yes (decision E), recorded in record 0062. (Accepted the default.)
- Q: Are the names that the revision chose accepted? → A: Yes, with the change of the settings above. (Accepted the
  default.)
- Q: How does the worker read Git and install wheels? → A: The runtime image gets the `git` and `uv` programs at
  fixed versions; no Git library as a Python dependency. (Accepted the default.)

Open questions closed by this session: the adapter projects that require another project, a directory inside a
Git repository, the activation of a newer kept version, the count of kept versions, `--check` on a source, the
mirror credential, the build job of a lost worker, the release of one adapter, and the supported platforms.

### Session 2026-11-30, third (answers of the product owner to the critique of 2026-11-30)

The product owner answered the four open points of the critique with "I agree with the recommendation 1 to 4".
Each answer below is the recommendation as it was written.

- Q: How is a fixed version of a maintained adapter installed while its name is reserved (critique P1 and X1)? →
  A: A reserved name can be installed only from an adapter source whose address is the OpsMill repository
  (`https://github.com/opsmill/infrahub-sync`), and only at a release tag of that repository; Sync records the
  commit that the tag resolves to. A commit identifier alone is not accepted for a reserved name, because GitHub
  serves the commits of forks through the address of the parent repository, and only OpsMill can create a tag
  there. A source archive or a prebuilt file under a reserved name stays refused. The release of one adapter
  (FR-047) therefore produces a release tag in that repository and the PyPI package. SC-001 and User Story 1 use
  this path. (Accepted the recommendation.)
- Q: Does the change of principle III for `genericrestapi` join the amendment of principle VI (critique E1)? → A:
  Yes. Principle III is amended in the same change as principle VI, one version, 2.1.0 to 2.2.0: `genericrestapi`
  MAY be part of the Sync package, as a base that other adapters build on, next to the Infrahub adapter.
  (Accepted the recommendation.)
- Q: What does `--check` do for an adapter source (critique P3)? → A: It runs on a worker as a job, and that job
  record is stored, marked as a check. A check stores no version, no file and no history entry; only the record of
  the job that ran it. (Accepted the recommendation.)
- Q: Which labels do the commands of adapter sources and of the package index get in `AGENTS.md` (critique P4)?
  → A: `adapters sources create`, `adapters sources set-token`, `adapters sources delete` and
  `adapters package-index set` need human approval; the commands that list or show adapter sources and the package
  index are safe. (Accepted the recommendation.) *Changed on 2026-12-02 (second session): the
  `adapters package-index` commands are removed.*
- Also accepted: a local path dependency is refused, except the path to Sync itself, because the image provides
  Sync (FR-075). The decisions that the second session replaced are I and J, not H and I. (Accepted the
  recommendation.)

Open questions closed by this session: the install of a fixed maintained adapter under a reserved name, the
amendment of principle III, and `--check` on an adapter source.

### Session 2026-11-30, fourth (decided by the product owner)

The product owner answered "I agree with both". Each answer below is the proposal as it was written.

- Q: How many build paths does Sync keep? → A: One. The build code of the worker, with its rules (decision D: no
  code of the project runs, wheels only from the package index checked against `uv.lock`, the adapter's own code
  copied as files, no build backend), is the only build code. Three callers use it: the build job of the worker,
  the stage of the image build that builds the maintained adapters into the image, and CI
  (`workflow-tests.yml` builds every project). `infrahub-sync adapters build` stays only as a thin command that runs
  the same code locally, to make a prebuilt adapter file on a computer with network for a site without one.
  Removed: the path through `uv export`, `uv build` and the build backend in `infrahub_sync/adapter_files/build.py`,
  the parity test between two build paths (critique E2), the option `local-projects` (critique E3, task T148), and
  the support for adapters with compiled code of their own. This changes decision C: a prebuilt file is now only
  for sites with no network, and an adapter whose project needs compiled code of its own is not supported in 3.0.
  (Decided by the product owner.)
- Q: How are the maintained adapters distributed? → A: One PyPI package for each adapter
  (`infrahub-sync-<name>`), for authors who extend a maintained adapter, published by the same release mechanism
  that publishes `infrahub-sync` from a tag. In addition, each adapter release creates a GitHub release at its
  release tag with the prebuilt adapter file attached, for sites with no network. (Decided by the product owner.)

A consequence written into this revision: the build code imports nothing (decision D), so `adapters build` no
longer checks that the adapter loads from the file; the first import is in a run (FR-046).

### Session 2026-11-30, fifth (decided by the product owner)

The product owner answered "I agree with the recommendation. Go fix it."

- Q: Which package index do the image build and CI use for `ipfabricsync`, whose lock takes `urllib3-future` from
  another index than the public one? → A: The package index setting accepts, besides the main index, a list of
  additional indexes, set by the operator and never by the project. Each additional index may have its own access
  values (a user name and a password), encrypted like those of the main index and released under the same rules
  of the amended principle VI: only to the `worker` account, only for a build job in progress, and only to the
  address stored with the value. A project still cannot name an index: `installer-arguments` is refused, and
  `[tool.uv]` and `uv.toml` are ignored. The image build stage and CI pass the `urllib3-future` isolation index
  (`https://jawah.github.io/urllib3.future/isolation/simple/`) as an additional index, given by the caller. A deployment with only PyPI still runs
  the `ipfabricsync` version from the image; it needs the additional index only to build `ipfabricsync` from
  source. The SHA-256 values of `uv.lock` still bind every file, so an additional index cannot provide another
  file. The author guide and the operator documentation state this case. The CLI and the API of the package index
  setting add, list and remove an additional index; in `AGENTS.md` a change needs human approval and showing is
  safe. (Accepted the recommendation.) *Changed on 2026-12-02 (second session): the additional indexes are the
  worker setting `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS`, and their user names and passwords come from a file of
  the deployment's secrets; the CLI and the API of the setting are removed.*
- Q: Does `adapters build` keep a load check? → A: No. The build code imports nothing; the first import happens in
  a run, through the loading checks; the project tests in CI still import the adapter (FR-046). (Accepted the
  recommendation.)
- Q: Does the install refuse a prebuilt file whose adapter package holds compiled code? → A: Yes, with
  `adapter-compiled-code-not-supported`; compiled libraries that the file carries stay accepted (FR-015, FR-067).
  (Accepted the recommendation.)

Open question closed by this session: the package index of the image build and of CI for `ipfabricsync`.

### Session 2026-11-30, sixth (decided by the product owner)

The product owner's words: "Add demo in the publish local system, add to the previews with a profile similar to
netbox and infrahub idea", after accepting this proposal: "a package index inside the development stack; a new task
`invoke adapters.publish-local` builds the maintained adapter packages and copies them into that index; you add that
index as an additional index in the Sync package index setting; nothing is published outside the machine; place it
early in Phase 11, right after the build in the worker and the package index setting".

- Q: How can the product owner try, show and test the adapter features on a live instance before anything is
  published to PyPI? → A: The development stack gets a package index of its own, in a Compose profile
  `package-index` like the `infrahub` profile. `invoke adapters.publish-local` builds the maintained adapter
  packages (`infrahub-sync-<name>`) and writes them, with a generated simple index, into that package index. The
  `preview` and `demo` presets select the profile, and `dev.demo` adds the index as an additional index of the
  package index setting, so that the demo is ready to install from an adapter source or a source archive and to
  build an adapter that extends `infrahub-sync-netbox`. Nothing is published outside the computer. (Decided by the
  product owner.) *Changed on 2026-12-02 (second session): the `preview` and `demo` presets set the worker setting
  `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` to the index, in place of a change through the Sync API.*

### Session 2026-12-01 (decided by the product owner)

FR-020 and FR-047 conflicted. FR-020 refused a prebuilt file under a reserved name, and the reserved names are those
of the list of the image, so every maintained adapter. FR-047 and decision C say that a site with no network
installs the prebuilt file that an adapter release attaches. The options and the conflict are in
`overnight-log.md`, section "Blocked". The product owner chose option B.

- Q: How does a site with no network install a new version of a maintained adapter, whose name is reserved? → A:
  A prebuilt file under a reserved name is accepted only when the administrator gives an explicit option of the
  install of a prebuilt file (`adapters install --file FILE --allow-reserved-name`; the query parameter
  `allow_reserved_name` of `POST /api/adapters/install/file`). Sync records "prebuilt file under a reserved name"
  in the history entry and in the event, and warns. The name stays protected against an install by mistake. An
  administrator who gives the option takes the origin of the file on trust, as for any prebuilt file. `infrahub`
  and `genericrestapi` stay refused, with or without the option. A source archive, a project directory and an
  adapter source do not take the option. (Decided by the product owner: option B.)
- Q: Does an administrator install and update adapters only from the CLI, or also in the web interface? → A: The
  web interface gets an Adapters page, "Sources on the side", as
  [adapters-page-decision.md](adapters-page-decision.md) records. A side column lists where adapters come from:
  all adapters, the Sync image, each adapter source, the uploaded files, and "Add a source" for an administrator.
  An administrator installs from an adapter source or from a `.zip`, updates an adapter from its row, and adds an
  adapter source whose name the page computes from its address, without leaving the page. The page reads each
  `.zip` to choose between the prebuilt file and the source archive. The open items of that record stay out of
  scope, with the defaults it states. (Decided by the product owner after two rounds of prototypes: "Lgtm".)
  FR-084 to FR-090 and SC-017.
- Q: Does the CLI compute the name of a new adapter source from its address, as the Adapters page does? → A: Yes.
  `infrahub-sync adapters sources create [NAME] --address URL`: without `NAME`, the CLI computes the name with the
  same rule, adds `-2` or `-3` to a name that is taken, and prints the name it used. With `NAME`, nothing changes.
  The Sync API still requires the name. (Decided by the product owner on 2026-12-01: fix the CLI as well.) FR-087.

### Session 2026-12-02 (decided by the product owner, after a Codex check of the specification against the code)

A Codex check of this specification against the code found four places where the text and the code disagreed. The
product owner accepted the proposed answer for each ("Ok for all").

- Q: FR-055 says that a check of a source archive or an adapter source reads only the declaration and runs no build,
  while the code refused that check when the package index setting is `none`. Which rule wins? → A: FR-055. With
  the setting `none`, a check of a source archive is answered (`200`, `libraries_checked: false`), and a check of an
  adapter source is accepted (`202`, a job marked as a check) and its worker runs it: the worker reads the repository
  with the token, reads the declaration and the lock, validates the configurations, downloads nothing and builds
  nothing. An install without `--check` is still refused with `adapter-source-builds-disabled`, and a build never
  runs with `none`. (Decided by the product owner.) FR-055, FR-068. *Changed by the second session of 2026-12-02:
  the value `none` is replaced by prebuilt-only mode, which refuses a check too.*
- Q: FR-073 says that the download step MUST NOT write a credential into an environment, while the download step
  gives the user name and the password of an index to `uv` in its environment, and the reader of an adapter source
  gives the token header to `git` in `GIT_CONFIG_VALUE_*`. Neither program runs code of the project, and `uv` takes
  a credential only from its environment, the address or a netrc file; an address would put the password on the
  command line. Which rule holds? → A: Narrow FR-073. A credential MAY be in the environment of the one `uv` process
  of the download step for its index, and of the `git` processes that read the adapter source, each started with an
  environment built for it, with nothing copied from the worker. It MUST NOT be in any other environment: not the
  build process, and not an image, a log or a record. (Decided by the product owner.) FR-073. *Changed by the
  second session of 2026-12-02: the worker copies the proxy variables of its environment into these environments
  (FR-073a); nothing else is copied.*
- Q: FR-069 and the contract say that the access values of a build job go "only to the worker that took it". The
  Sync API authenticates the shared `worker` account and compares the worker identity that the job stores with the
  worker identity that the request sends, so any holder of the worker token who knows the worker identity of a
  job can ask for the access values of that job. What does the requirement state? → A: Record this as an accepted
  limit of the shared worker account. The requirement states what the Sync API enforces: the values go only to the
  `worker` account, only for a job in the state `building`, and only with the worker identity that took the job.
  Every worker shares one account and one token, so the worker identity is not a proof of which worker asks. A
  separate credential for each worker is out of scope for this specification. No code change. (Decided by the
  product owner.) FR-069, Assumptions.
- Q: FR-075 says that a request whose lock takes a library from a local path is refused when it is sent. For an
  adapter source the Sync API reads no repository, so it cannot refuse the lock when the request is sent. When is
  such a request refused? → A: Correct FR-075 to state both cases. A source archive is refused when it is sent
  (`422 adapter-source-local-path`). For an adapter source the worker reads the lock and ends the build job
  `failed` with `adapter-source-local-path`, before any download. No code change. (Decided by the product owner.)
  FR-075.

### Session 2026-12-02, second (source builds as deployment configuration, decided by the product owner)

The product owner's words: "We need to be able to handle proxies, and cert without rebuilding anything, moving the
source builds as deployment make sense". The product owner accepted the four answers below. The package index of a
source build, the user names and passwords of its indexes, a proxy and a certificate bundle describe the host. They
are not settings that an administrator changes through the CLI or the API. How other tools configure the same
values is summarized in [research.md](./research.md), R26.

- Q: Where does the worker read the package indexes of a build, their user names and passwords, the proxy and the
  certificates? → A: From its own environment, which the deployment sets (Compose environment and secrets,
  Kubernetes ConfigMap and Secret), when the worker starts, with no image rebuild:
    - the main index in `INFRAHUB_SYNC_BUILD_INDEX_URL` and the additional indexes in
      `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS`;
    - the user name and the password of each index from one netrc file of the deployment's secrets, which
      `INFRAHUB_SYNC_BUILD_NETRC_FILE` names;
    - the standard proxy variables `HTTPS_PROXY`, `HTTP_PROXY` and `NO_PROXY`, and their lower-case forms;
    - the certificates of the existing setting `INFRAHUB_SYNC_CA_CERTIFICATES`.

  The worker passes these values, and nothing else of its own environment, to the `uv` process of the download step
  and to the `git` processes that read an adapter source, each in an environment built for that process. Before
  this session the proxy variables reached neither program, so a worker behind a proxy could not build or read a
  repository. The narrowed FR-073 of the first session of 2026-12-02 stays for credentials: a credential is in the
  environment of the one `uv` or `git` process that needs it only. Its words "with nothing copied from the worker"
  change: the proxy variables are copied. (Decided by the product owner on 2026-12-02.) FR-068, FR-073,
  FR-073a.
- Q: How does a deployment install only prebuilt adapter files? → A: The Sync API has one deployment setting,
  `INFRAHUB_SYNC_SOURCE_BUILDS` (`true` by default; `false` turns source builds off). With `false`:
    - `POST /api/adapters/install/source` and `POST /api/adapters/install/adapter-source` are refused, also with
      `check`. This reverses the answer on FR-055 of the first session of 2026-12-02 for this mode, because a check
      of an adapter source still reaches the network to read the repository;
    - the Sync API tells every signed-in account whether source builds are on, through a read route;
    - the CLI refuses `adapters install DIRECTORY` and `adapters install --source`, with or without `--check`, with
      the message of the refusal, before it uploads anything;
    - the Adapters page hides "Install from <source>" and "+ Add a source", its drop area accepts only a prebuilt
      file and refuses a source archive with "Building from source is turned off on this deployment", and Update
      offers only a `.zip`.

  (Decided by the product owner on 2026-12-02.) FR-055, FR-068a, FR-068b, FR-090a.
- Q: What is removed? → A: The package index setting of the Sync API (`GET` and `PUT /api/adapter-package-index`,
  `POST` and `DELETE /api/adapter-package-index/additional-indexes`), the `adapters package-index` commands, the
  stored and encrypted user names and passwords of the indexes, and the index part of the release route
  `POST /api/worker/adapter-builds/{build_job_id}/credentials`, which keeps only the token of an adapter source.
  Adapter sources and their encrypted tokens stay in the Sync API, because a token belongs to a repository, not to
  the host. (Decided by the product owner on 2026-12-02.) FR-068, FR-069, FR-072a, FR-049c.
- Q: What does the documentation of a deployment show? → A: Examples for Compose (environment and secrets) and for
  Kubernetes (ConfigMap, Secret, and the trusted certificate bundle that OpenShift injects into a ConfigMap), written
  in a later change. This specification says what they must show. (Decided by the product owner on 2026-12-02.)
  FR-080.
- Q: A run loads adapter code in the worker's container, and a process that the worker starts inherits the
  worker's environment, so adapter code of a run could read the netrc file and the index settings. Is that
  accepted? → A: No. A dedicated build worker runs the build jobs: build jobs go to a work pool of their own and to
  a worker service of their own, and only that worker has `INFRAHUB_SYNC_BUILD_NETRC_FILE` and the index settings.
  The workers that run syncs never have the netrc file or the index settings. The proxy variables and the
  certificates of `INFRAHUB_SYNC_CA_CERTIFICATES` stay on every worker, because runs need them and they are not
  secret. The other choices of this revision listed below are accepted. (Decided by the product owner on
  2026-12-02.) FR-068, FR-068c, FR-073a, FR-080.

The answers above name the settings that this revision chose. Choices made while writing this revision, inside the
answers, and not decided by the product owner (the product owner accepted the first seven on 2026-12-02):

- The names `INFRAHUB_SYNC_BUILD_INDEX_URL`, `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS`,
  `INFRAHUB_SYNC_BUILD_NETRC_FILE` and `INFRAHUB_SYNC_SOURCE_BUILDS`. The decision gave the first two and the last as
  examples. The additional indexes are separated by spaces.
- The user names and passwords come from a netrc file, not from environment variables. One file holds the values of
  any number of indexes with no numbered variable names, and Compose secrets and Kubernetes Secrets arrive as files.
  The `default` entry of a netrc file is not used, so a password never goes to a host that the file does not name.
- The read route is `GET /api/me`, field `source_builds`. `/api/me` already returns `approval_required`, a deployment
  setting that clients read to decide what to offer, and the Adapters page already reads it for the administrator
  level. `GET /api/adapters` is a paged list, and `GET /api/health` answers without sign-in and reports a status,
  not a setting.
- `infrahub-sync whoami` prints `source_builds`, as it prints `approval_required`.
- `adapters build`, the image stage and CI pass the proxy variables of their own environment to `uv` too, because
  they run the one build code (FR-081).
- The `preview` and `demo` presets both set `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` (FR-083), because both select
  the profile of the local index. Before, only `dev.demo` added the index through the Sync API.
- The build work pool is named by `INFRAHUB_SYNC_BUILD_WORK_POOL` (default `infrahub-sync-build`), next to
  `INFRAHUB_SYNC_SERVICE_WORK_POOL`. Build jobs are flow runs of a second deployment of the service flow, bound to
  that pool, so the orchestrator hands them only to a worker that polls it (FR-068c).
- The worker command takes `--role sync` (the default) or `--role build`. A `sync` worker refuses to start when its
  environment sets `INFRAHUB_SYNC_BUILD_INDEX_URL`, `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` or
  `INFRAHUB_SYNC_BUILD_NETRC_FILE`, so a mistake of the deployment is found at start and not in a run (FR-068c).

### Consistency fixes after the analysis of 2026-11-30

These are technical corrections inside the decisions above, made after a consistency analysis of the specification,
the plan and the tasks. They are not decisions of the product owner.

- The download step takes a target (the processor type and the Python version, given to `uv` as
  `--python-platform` and `--python-version`). The build job of a worker targets its own platform and Python;
  `adapters build`, the image stage and the release workflow name theirs (FR-045, FR-073).
- The `package-index` service of the development stack also publishes on `127.0.0.1:8443`, and the demo
  documentation locks against `https://localhost:8443/simple/` with `SSL_CERT_FILE` set to the development
  certificate authority bundle (FR-083).
- The release workflow of the adapters is a caller of the one build code and passes the `urllib3-future` isolation
  index; it attaches one file for each processor type of the image (FR-047, FR-081, FR-082).
- The download step does not rely on the order in which `uv` reads indexes: for each library, the download step uses the index that its `uv.lock` entry names when that address is the main index or an additional index of the setting; otherwise it uses the main index, and when the main index does not hold the locked file, each additional index in its order (FR-073).
- The download step trusts the certificates of `INFRAHUB_SYNC_CA_CERTIFICATES` in every deployment, not only in the
  development stack (FR-068, FR-073).
- The user names of the package index setting are encrypted with the passwords and never shown, as FR-072a and the
  answer of the second session state: the routes and the CLI say only whether access values are set
  (`access_values_set`). `contracts/http-api.md`, `contracts/cli.md` and `data-model.md` showed the user name in
  plain text, which was the defect (chunk 9 of Phase 11).
- A Sync release attaches the `image_adapters.json` of each of its two images, one for each processor type, because
  an adapter with compiled libraries has another version on each processor type; `contracts/adapter-file.md` said
  one list (chunk 14 of Phase 11, decision K).
- "A release tag of the OpsMill repository" is any tag of it, a Sync release tag included: an adapter version that
  only a Sync release published exists only at that Sync tag. The release workflow of one adapter makes tags
  `adapters/<name>/<version>` (chunks 10 and 14 of Phase 11, FR-020, FR-047).
- "The OpsMill repository" of FR-020 is `https://github.com/opsmill/infrahub-sync` in the spellings that GitHub
  serves as the same repository: any letter case of the scheme and of the host, one trailing `/` and one trailing
  `.git`, so the clone address counts. Chunk 10 of Phase 11 had compared the address exactly, which refused the clone
  address that the earlier contract examples used (review fixes of Phase 11).

### Session 2026-12-05 (adapters installed from Git, with no build worker and no adapter file, decided by the product owner)

In a meeting on 2026-12-04, Damien Garros asked why `uv`, with its cache and `uv.lock`, is not enough
([meeting notes](https://app.notion.com/p/opsmill/42c228b830258102a145dd492d04408d)). The product owner decided the
points below on 2026-12-05. The facts checked in the code that day, the proposals of the agent and the open questions
are in [`handoff-2026-12-05.md`](./handoff-2026-12-05.md). The session of 2026-12-07 answers the open questions.
These decisions replace the earlier sessions where they conflict. The requirements below this section were rewritten
for this model on 2026-12-07, as [`requirements-map-2026-12-07.md`](./requirements-map-2026-12-07.md) lists.

1. No build worker and no build process. The service `sync-build-worker`, its work pool, the `build` role of the
   worker, the build jobs and the build process are removed.
2. No adapter file. No zip archive is built, stored in S3 or attached to a release. The install of a prebuilt file
   (`adapters install --file`, `--allow-reserved-name`) and `adapters build` are removed.
3. The source of a version is fetched from Git once and stored in the product store. The product owner compared it
   to the local copy of a repository that Infrahub keeps.
4. A deployment needs network access, "at least a proxy or a mirror of PyPI when downloading". Sync no longer
   supports a site with no network.
5. The maintained adapters are not published to PyPI. They are distributed from Git only, from
   [`opsmill/infrahub-sync-adapters`](https://github.com/opsmill/infrahub-sync-adapters).
6. That repository becomes a uv workspace "to solve the duplicate and path issue", for example for
   `peeringmanager`, which uses `genericrestapi`. The workspace is not meant for isolation. Out-of-date text and
   duplicate code in that repository are removed.
7. Only "the latest download one" is active. An earlier version can no longer be activated.
8. The package index settings of builds and the reserved adapter names are removed.
9. The Sync image carries no adapter.
10. "We will add the infrahub adapter from git at bootstrap/startup." The session of 2026-12-07 gives the meaning.
11. Each sync worker installs every active version before a run needs it ("pre-heat"), at its start and after an
    adapter update. A run still installs its version itself when pre-heat has not finished.
12. Sync removes what the new model leaves behind on the workers and in the product store.
13. `opsmill/infrahub-sync-adapters` "will become public after the test". A deployment then needs no token to
    install a maintained adapter.
14. After a Sync upgrade, "some kind of migration forcing an update on the adapter" applies to the adapters that
    cannot run under the new release.

### Session 2026-12-07 (answers of the product owner to the open questions of 2026-12-05)

The product owner answered these questions on 2026-12-07, in a session with the agent. Each answer names the
question of [`handoff-2026-12-05.md`](./handoff-2026-12-05.md) that it settles.
The answers on the uv workspace, on `genericrestapi` as a member and on the member rule of the lock check are
implemented outside this specification, from [`brief-adapters-workspace.md`](./brief-adapters-workspace.md).

- Q: Branch `feat/git-only-adapter-alpha` (commit `43e1c591e`, 2026-12-04) was written before the decisions of
  2026-12-05 and conflicts with five of them. It still installs on the build worker. It stores no source; a worker
  that lacks a copy asks the Sync API, which fetches from Git again. It keeps activation. It installs a version only
  at its first run. It keeps one lock for each adapter. Which holds? → A: The decisions of 2026-12-05. The
  implementation reuses three parts of the alpha branch:
    - the install of locked wheels on a sync worker (`infrahub_sync/adapter_files/git_runtime.py`);
    - the directory cache with leases;
    - the index setting of sync workers (`INFRAHUB_SYNC_RUNTIME_INDEX_URL`).
- Q: Who fetches the source from Git (question 2)? → A: The Sync API, during the install request. The fetch happens
  once for each version, so runs and pre-heat never contact Git. The token of the adapter source never leaves the
  Sync API. Install no longer uses a job, a claim, or the worker route that released the token to a build.
  Consequence: the Sync API, which holds the encryption key and every stored credential, needs outbound access to
  the Git addresses that administrators register, and needs the proxy variables.
- Q: Where is the fetched source stored (question 3)? → A: In PostgreSQL. Each version has one row, written in the
  same transaction as the version row and the history entry. The row holds the adapter directory, the root
  `pyproject.toml` and `uv.lock` of the workspace, and the workspace members that the adapter uses. It holds no
  wheels. A size limit refuses an install whose source is too large. No adapter object is written to S3.
- Q: What does a run check its installed files against (question 4)? → A: Against a manifest that the worker keeps
  next to the installed directory. The worker builds the directory in a scratch location from verified inputs. The
  stored source is checked against its SHA-256 in PostgreSQL, and `uv --require-hashes` checks each wheel against
  the lock. The worker then computes the digest of the directory, writes it to the manifest, and publishes both by
  atomic rename. Each run computes the digest of the directory again and compares it with the manifest before the
  import. The check works on any processor type. The single digest that the alpha branch stores in PostgreSQL does
  not: amd64 and arm64 install different wheels. The check finds a partial, stopped or damaged directory. It does
  not protect against an installed adapter that rewrites both the directory and the manifest. Such an adapter
  already holds the credentials of the worker, as before this change.
- Q: How does a Sync release name the adapter versions that a start installs (questions 5 and 18)? → A: Through a
  data file in the Sync Python package, which replaces `/opt/infrahub-sync/image_adapters.json`. Sync installed
  with `pip` therefore carries it too. For each maintained adapter, the file gives:
    - the name;
    - the repository address;
    - the directory;
    - the tag;
    - the full commit SHA.

  The start fetches by commit SHA. The tag is recorded for display only, so a tag moved to another commit does not
  change what a start installs.
- Q: What does "the infrahub adapter from git at bootstrap/startup" mean (question 6)? → A: The Infrahub adapter
  leaves the Sync package and becomes a project of `opsmill/infrahub-sync-adapters`. The product owner said: "we
  should add the latest infrahub adapter, this way we do 2 things: add the official adapter repo, add infrahub
  adapter". On a new deployment, bootstrap does two things. It registers `opsmill/infrahub-sync-adapters` as an
  adapter source. It then installs the Infrahub adapter at the commit that the list of the release names.
  "Latest" means the latest version when the release was made, so two deployments of the same release run the
  same code. Principle III of the constitution needs an amendment. Every plan and sync needs the Infrahub adapter,
  so a deployment can run nothing until that install succeeds.
- Q: The Infrahub module is used outside the plan and sync stages. How much of it moves? → A: All of it, "for
  now". This covers four uses:
    - `PeerResolver`, used by the write surface of verify, apply and resume (`infrahub_sync/plan/write_surface.py`);
    - the SDK configuration and endpoint resolution, used by branch review in the Sync API
      (`infrahub_sync/service/branch_review.py`);
    - `InfrahubAdapter`, used by the Sync engine (`infrahub_sync/potenda/__init__.py`);
    - the destination module named by the runtime schema (`infrahub_sync/runtime_schema/worker.py`).

  Consequences:
    - The Sync API installs and pre-heats the Infrahub adapter, as a sync worker does.
    - Verify, apply and resume load adapter code. Before this change they loaded none.
- Q: Which Infrahub adapter version do verify, apply and resume of a saved plan use when a newer version was
  installed after the plan? → A: The version that the plan recorded, so the code that writes is the code that
  planned. The cleanup rule keeps the source of that version while the run is unfinished. If that version cannot
  run under the current Sync, for example after an upgrade, apply is refused and a new plan is needed.
- Q: How does the migration recognise a maintained adapter, now that reserved names are removed (question 17)?
  → A: By where its active version came from. The migration replaces an adapter only when its active version was
  installed from the official repository address and from the directory that the list names for it. An adapter of
  the same name from another repository or from a fork is never replaced. Its runs are refused with their cause
  until an administrator installs a version that can run.
- Q: In what order is a Sync release made (question 21)? → A: In four steps:
    1. The Sync release branch fixes `infrahub_sync/provided_libraries.json`.
    2. A workflow of `opsmill/infrahub-sync-adapters` locks each adapter again against those versions, runs its
       tests, and tags each adapter whose lock changed.
    3. The Sync release pull request updates the list with the new tags and commits. CI checks that
       `version_causes` (`infrahub_sync/service/adapter_health.py`) gives no cause for any listed adapter under
       the libraries of the release.
    4. Sync is published to PyPI and the image is built.

  A release whose list fails the check cannot be published. An adapter does not need the new Sync on PyPI first.
  Its version range admits Sync (`sync_versions`), and Sync is never installed from an adapter lock. The check of a
  run compares ranges, not exact versions. It refuses a version in three cases:
    - the running Sync is outside the version's `sync_versions` range;
    - a library that the adapter carries requires a library that Sync provides, at a version that the running
      Sync does not satisfy;
    - the adapter carries a library that Sync now provides.

  An adapter that OpsMill does not maintain is therefore refused after a Sync release only in these three cases.

  *Completed on 2026-12-07: the code has a fourth case, `adapter-library-missing`.*
- Q: Which version is "the latest", and what does an install of a name and version that already exists do
  (question 10)? → A: The active version is the one installed most recently, even when its number is lower. An
  administrator goes back to an earlier version by installing its tag. A name and version keeps one source checksum.
  An install of the same name and version with the same checksum makes it active again, and stores its source
  again if the source was removed. An install of the same name and version from a commit with another checksum is
  refused with `409 adapter-version-exists`.
- Q: Where do installed versions live on a sync worker, and what is removed (question 13)? → A: The installed
  directories and the `uv` cache are kept on one disk volume that allows the execution of compiled libraries: a
  named volume in Compose, and an `emptyDir` or a persistent volume in Kubernetes. They replace the tmpfs of
  512 MiB. Because the two share one file system, `uv` links files instead of copying them. A restart that keeps
  the volume finds its versions ready. Runs read files that are used often from the page cache of the kernel.
  Pre-heat removes only versions that are no longer active and that no running stage leases. It never removes an
  active version.
- Q: Does each worker report which versions it has ready (question 13)? → A: Yes. Each worker records the versions
  that it has ready and the last pre-heat error. The health page and `adapters show` give, for each version, the
  number of workers that have it ready.
- Q: When is the stored source of a version that is no longer active removed? → A: The expiry task (`sync:expiry`)
  removes it when the version is not active and no unfinished run uses that version. A finished run keeps its
  record of the version, the commit and the SHA-256 of the lock, but not the code. Version rows and history rows
  are kept.
- Q: What does a start do when it cannot reach Git or the package index, or when the install is refused
  (question 11)? → A: The start continues. Bootstrap logs the failure and completes, so the Sync API starts and an
  administrator can fix the proxy, the token or the network. The adapter list and the health page show the pending
  install or migration with its cause. The Sync API tries again at an interval, and an administrator can start the
  install of the listed version. Until it succeeds, a run that needs the adapter is refused with its cause.
- Q: Where does `genericrestapi` live (question 8)? → A: It leaves the Sync package. It becomes a member of the
  workspace of `opsmill/infrahub-sync-adapters` and an adapter that can be installed on its own. `peeringmanager`
  and `webex` depend on it as a member, and their copies of its code are removed. The Sync package then holds no
  adapter. The principle III part of record 0064 is replaced.
- Q: Does the upload of an adapter source stay (question 7)? → A: No. An install always names an adapter source, a
  tag or a full commit, and a directory. `adapters install DIRECTORY`, the upload routes and the zip panel of the
  web interface are removed. Every installed version has a commit SHA and a repository address.
- Q: What happens to `INFRAHUB_SYNC_SOURCE_BUILDS` (question 9)? → A: It is removed, with the `source_builds` field
  of `whoami`. A site that allows no install gives no account the `manage-adapters` permission.
- Q: May the package index or the proxy of the sync workers need a user name and a password (question 12)? → A:
  Yes, but the documented default is a public index, or a mirror or proxy that authenticates by network. A password
  is read from a netrc secret mounted on `sync-worker`. The documentation states that any installed adapter can
  read it, as it can already read the worker token and the database address.
- Q: Do the history rows of installs stay (question 14)? → A: Yes. A row records each install by an
  administrator, by bootstrap and by the migration. Each row gives the actor, the source address, the tag, the
  commit and the checksum. The actor is the account, or `start` for bootstrap and the migration. The `activate`
  action and the `file` and `image` source kinds are removed.
- Q: What tag format does `opsmill/infrahub-sync-adapters` use (question 15)? → A: `<name>/v<version>`, for example
  `netbox/v1.2.0`. Each adapter is released on its own, and the version in the tag is the version of its
  declaration.
- Q: How does a worker learn that a new version is active (question 16)? → A: Through a message, not a timer. The
  product owner said: "the api should send a message to the worker rather than having the worker polling all the
  time". The install transaction sends a PostgreSQL notification (`NOTIFY`). Each sync worker keeps one connection
  that listens (`LISTEN`) and pre-heats when a notification arrives. At its start and after each reconnection, it
  reads all active versions, so a notification sent while it was disconnected is not lost. Several Sync API
  replicas work, and no new service is needed. With a SQLite product store, the worker reads the active versions
  at its start only.
- Q: Which workspace members does the lock check accept (question 19)? → A: Only members inside the fetched tree. A
  dependency whose source in the root `uv.lock` is `editable` or `virtual` is accepted under three conditions:
    - the root `pyproject.toml` lists it as a member;
    - its path stays inside the fetched repository;
    - it has no build step of its own to run.

  The install copies those members as files, as it copies the package of the adapter. Every other path, directory,
  Git or URL source is still refused.
- Q: Does OpsMill publish anything for each adapter tag, now that the signed image does not cover adapters
  (question 20)? → A: An SBOM built from the adapter's `uv.lock` for each tag, in a later change. This change does
  not include it. The documentation states that the SBOM of the image does not cover adapters.
- Q: The Sync API imports the installed Infrahub adapter for branch review, inside the service that holds the
  encryption key and every stored credential. How is that treated? → A: Accepted and documented as a known risk, for
  now. Only the Infrahub adapter of the official repository, at the commit that the list pins, is expected there. An
  administrator who installs another Infrahub adapter gives it the privileges of the Sync API. The decision is
  reviewed again when the module is split.
- Q: Does the Sync API read the same package index settings as the sync workers? → A: Yes: the index address, the
  additional indexes, the optional netrc file and the proxy variables, so that both use one set of deployment values.
- Q: Where does an install get the version ranges that each locked library requires, which the run check needs?
  `uv.lock` records only the names and markers of dependencies, and with no build nothing reads the wheels. → A:
  During the install request, the Sync API reads the metadata of each locked wheel from the package index. It uses
  the PEP 658 metadata file, and downloads the wheel when a mirror does not serve that file. It checks the metadata
  against the hashes of the lock, stores the requirements of each library with its version, and keeps no wheel. This
  also checks at install that every locked file exists for both processor types. An install therefore needs the
  index to be reachable.
- Q: The lock pins each wheel's SHA-256, not the hash of its PEP 658 metadata file. How is that metadata trusted? →
  A: A worker checks it. The Sync API checks the metadata file against the hash that the index gives for it, and
  stores the requirements. When a worker installs the version, it reads the METADATA of the installed wheels, which
  match the lock hashes, and compares it with the stored requirements. A mismatch refuses the version on that worker
  and is reported as a pre-heat error is reported.

### Session 2026-12-08 (decided by the product owner)

- Q: Does an administrator keep a way to remove an adapter version by hand (`adapters remove` and
  `DELETE /api/adapters/{name}/versions/{version}`), which T261 removed on 2026-12-07? → A: Yes. The command and the
  route stay. They remove any version that is not the active version, and refuse the active version with
  `409 adapter-version-active`. The removal removes the stored source and marks the version removed, as the expiry
  task does, and its event `adapter.removed` names the account and the reason. A saved plan that is not applied, or
  a run that is not finished, does not stop the removal: a later verify, apply or resume of that plan is refused with
  `adapter-version-removed`, and the message says to make a new plan. A stage that runs at that moment keeps its
  lease and its installed directory and finishes; the workers remove the directory later, as for any inactive
  version. The removal of kept versions after an install stays removed. The expiry task does not change: it still
  keeps the stored sources that unfinished runs use.
- Q: Must an administrator give a reason for an adapter install, a check or a removal? → A: No. The reason is
  optional. `--reason` of `adapters install`, `adapters install --check` and `adapters remove` is optional, the
  install forms of the Adapters page no longer require it, and an install without a reason sends `null`. The history
  and the events record no reason, and `adapters history` shows an empty reason. A reason that is given keeps its
  checks. The install of a listed version at a start keeps its fixed reason, which names the cause.
  `adapter_history.reason` accepts `NULL` with no migration, because the adapter tables are new on this branch: a
  database created by an earlier build of this branch must be created again, or altered with
  `ALTER TABLE adapter_history ALTER COLUMN reason DROP NOT NULL`.
- Q: Does the work of Phase 14 go on a new branch, or into pull request #465? → A: Pull request #465 carries all the
  work of Phase 14. The adapter projects under `adapters/` leave this repository with it: they are in
  `opsmill/infrahub-sync-adapters` (branch `001-adapters-workspace`, no tags yet), and `genericrestapi` leaves the
  Sync package. The Infrahub adapter stays in `infrahub_sync/adapters/infrahub.py` until its interface is decided
  (T276 to T278, T280 to T283).
- Q: Can an install read a package index whose wheel links are percent-encoded? → A: Yes. A link whose file name
  writes the `+` of a local version as `%2B` matches the locked wheel. A deployment adds indexes with
  `INFRAHUB_SYNC_RUNTIME_INDEX_URL` and `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS`.

## User Scenarios & Testing *(mandatory)*

The user stories, acceptance scenarios and edge cases below were rewritten on 2026-12-07 for the sessions of
2026-12-05 and 2026-12-07. The product owner decided the model in those sessions and did not review the journeys.
[`requirements-map-2026-12-07.md`](./requirements-map-2026-12-07.md) lists each requirement and success criterion
with its status and the session answer that it follows.

### User Story 1 - Use a fixed version of a maintained adapter without a Sync release (Priority: P1)

*Drafted on 2026-12-07, not confirmed by the product owner.*

An administrator learns that OpsMill released a fix for the NetBox adapter, at the tag `netbox/v1.5.0` of
`opsmill/infrahub-sync-adapters`. The administrator installs the new version with one command, reads which
configurations are not valid with it, and the next runs of every configuration that names `netbox` use the fixed
adapter. The Sync image stays the same and no service restarts.

**Why this priority**: it is the reason for the change. Before it the same fix needed a new Sync image.

**Independent Test**: in a deployment with NetBox adapter 1.4 active, install 1.5 from the adapter source of
`opsmill/infrahub-sync-adapters` at its tag and in its directory, start a plan, and view the adapter version on the
run. The image digest is the same before and after.

**Acceptance Scenarios**:

1. **Given** NetBox adapter 1.4 is active and 40 configurations name `netbox`, **When** the administrator installs
   1.5 from the adapter source at `netbox/v1.5.0`, **Then** the Sync API fetches the source from Git during the
   request, stores it, and makes 1.5 the active version, and the history records the install with the account, the
   source address, the tag, the commit and the checksum. *Drafted on 2026-12-07, not confirmed by the product
   owner.*
2. **Given** the same deployment, **When** the administrator installs 1.5, **Then** Sync validates the latest
   configuration version of each of the 40 configurations and each configuration version that a schedule that is
   not deleted names, and the answer warns with each configuration that is not valid with 1.5, with its findings.
   *Drafted on 2026-12-07, not confirmed by the product owner.*
3. **Given** 1.5 is active, **When** a run of a configuration version that is valid with 1.5 starts, **Then** the
   run records the adapter name `netbox`, the version 1.5, the commit and the SHA-256 of the lock. *Drafted on
   2026-12-07, not confirmed by the product owner.*
4. **Given** a configuration version that is not valid with 1.5, **When** its next run starts, **Then** the run is
   refused with `adapter-version-not-validated` before any read, writes nothing, and does not count toward
   stopping its schedule. **When** the administrator registers a configuration version that is valid with 1.5,
   and changes the schedule to name it where a schedule names the earlier one, **Then** its next run is built with
   1.5. *Drafted on 2026-12-07, not confirmed by the product owner.*
5. **Given** 1.5 is active, **When** the administrator installs the tag `netbox/v1.4.0` again, **Then** 1.4 is the
   active version, although its number is lower, and the history records a new install. When the stored source of
   1.4 was removed, the install stores it again. *Drafted on 2026-12-07, not confirmed by the product owner.*
6. **Given** 1.4 is active, **When** the administrator installs 1.5 with `--check`, **Then** Sync reports the same
   list of configurations that are not valid, and nothing is stored or changed. *Drafted on 2026-12-07, not
   confirmed by the product owner.*
7. **Given** an account that is not an administrator, **When** it tries to install an adapter version, or to manage
   an adapter source, **Then** Sync refuses, and the account can still list the adapters, view an adapter version
   with its declaration, and view the history. *Drafted on 2026-12-07, not confirmed by the product owner.*
8. **Given** two sync workers are running, **When** the install of 1.5 completes, **Then** each worker installs 1.5
   into its own directory before a run asks for it, and `adapters show netbox` gives the number of workers that
   have 1.5 ready. *Drafted on 2026-12-07, not confirmed by the product owner.*

---

### User Story 2 - First plan in a new deployment (Priority: P1)

*Drafted on 2026-12-07, not confirmed by the product owner. Changed on 2026-12-07: the title was "First plan in a
new deployment with no adapter action". A new deployment installs the Infrahub adapter only, so the first plan of
a configuration that names `netbox` needs one install of the NetBox adapter.*

A team installs Sync in a network that reaches `github.com` and a package index, directly or through a proxy. At
the first start, Sync registers `opsmill/infrahub-sync-adapters` as an adapter source and installs the Infrahub
adapter. The administrator installs the NetBox adapter from that adapter source, registers a configuration that
names `netbox`, and runs `plan`.

**Why this priority**: every plan and every sync needs the Infrahub adapter. Before this change it was part of the
Sync package. A deployment can run nothing until its install succeeds.

**Independent Test**: start a new deployment with access to GitHub and to the public package index, list the
adapter sources and the adapters, install the NetBox adapter, register a configuration that names `netbox`, and run
a plan. Then start a second new deployment with no route to GitHub, and view the adapter list and the health page.

**Acceptance Scenarios**:

1. **Given** a new deployment, **When** it starts for the first time, **Then** the adapter sources list
   `opsmill/infrahub-sync-adapters`, the adapter list shows the Infrahub adapter at the version that the list of
   the Sync release names, and its history entry gives the actor `start`. *Drafted on 2026-12-07, not confirmed by
   the product owner.*
2. **Given** that deployment, **When** the administrator installs the NetBox adapter from that adapter source,
   registers a configuration that names `netbox` and runs `plan`, **Then** the plan is built, and the run records
   the NetBox adapter version and the Infrahub adapter version. *Drafted on 2026-12-07, not confirmed by the
   product owner.*
3. **Given** a plan built from recorded source and destination data before this change, **When** the same data is
   planned after this change with the same adapters, **Then** the two plans are identical. *Drafted on 2026-12-07,
   not confirmed by the product owner.*
4. *Removed on 2026-12-07: a deployment of an alpha release that starts with this release. Its adapter versions
   came from the Sync image or from `https://github.com/opsmill/infrahub-sync`, not from the official address of
   `opsmill/infrahub-sync-adapters`, so the migration does not replace them. What such a deployment does is not
   known (see "Open Questions").*
5. *Removed on 2026-12-07: a start that adds a newer version of the image as a kept version. The image carries no
   adapter (decision 9 of 2026-12-05) and no version is kept.*
6. **Given** a new deployment that cannot reach GitHub, **When** it starts, **Then** bootstrap logs the failure and
   completes, the Sync API starts, the adapter list and the health page show the pending install of the Infrahub
   adapter with its cause, and a plan is refused with that cause. **When** the administrator corrects the proxy
   setting and the Sync API tries again, or the administrator starts the install of the listed version, **Then**
   the Infrahub adapter is installed and a plan can run. *Drafted on 2026-12-07, not confirmed by the product
   owner.*

---

### User Story 3 - Install an adapter from a Git repository (Priority: P1)

*Drafted on 2026-12-07, not confirmed by the product owner. Changed on 2026-12-07: the title was "Install an adapter
from its source". An install always names an adapter source, a tag or a full commit, and a directory (answer to
question 7).*

An administrator, or an author outside OpsMill, has an adapter project in a Git repository: a directory with the
declaration and the package of the adapter, and a `uv.lock`. The administrator records the repository as an
adapter source and installs the adapter from it at a tag or a full commit, in a directory, with one command. No
code of the project runs before the first run imports it.

**Why this priority**: it is how a fix or a new adapter reaches a deployment (decision C). It is now the only way
to install an adapter.

**Independent Test**: record a test repository as an adapter source, install its adapter at a tag, and start a plan.
Install a test project whose build backend and whose modules write a marker file when they run, and check that no
marker file exists after the install and the pre-heat.

**Acceptance Scenarios**:

1. **Given** an adapter source for a public repository, **When** the administrator installs from it at a tag and in
   a directory, **Then** the Sync API fetches the source during the request, stores it with its SHA-256 in the same
   transaction as the version row and the history entry, and the history records the adapter source, its address,
   the tag, the directory and the commit SHA that the tag named. *Drafted on 2026-12-07, not confirmed by the
   product owner.*
2. **Given** an adapter source for a private repository with an access token, **When** the administrator installs
   from it, **Then** the Sync API reads the repository with that token, the token is sent to no other address,
   leaves the Sync API in no request, and no answer, CLI output, log line or record holds it. *Drafted on
   2026-12-07, not confirmed by the product owner.*
3. **Given** a project without `uv.lock`, **When** the administrator installs it, **Then** it is refused and nothing
   is stored. *Drafted on 2026-12-07, not confirmed by the product owner.*
4. **Given** a project whose lock takes a library from a local path that is not a member of the workspace, **When**
   the administrator installs it, **Then** it is refused, and the message names the dependency. *Drafted on
   2026-12-07, not confirmed by the product owner.*
5. **Given** a project whose source, with the workspace files and members it uses, is larger than the size limit,
   **When** the administrator installs it, **Then** it is refused, the message names the limit, and nothing is
   stored. *Drafted on 2026-12-07, not confirmed by the product owner.*
6. **Given** NetBox adapter 1.5 installed from one commit, **When** the administrator installs 1.5 from another
   commit whose source has another checksum, **Then** it is refused with `409 adapter-version-exists`. *Drafted on
   2026-12-07, not confirmed by the product owner.*
7. **Given** a test project whose build backend and modules write a marker file when they run, **When** the
   administrator installs it and the sync workers pre-heat it, **Then** no marker file exists anywhere. *Drafted on
   2026-12-07, not confirmed by the product owner.*
8. **Given** a Sync API and sync workers that reach the network only through a proxy, whose deployment sets
   `HTTPS_PROXY` and a certificate of an internal certificate authority, **When** the administrator installs from a
   private adapter source, **Then** `git` in the Sync API and `uv` on the workers reach the repository and the
   package index through the proxy and trust that certificate, the image is not rebuilt, and no answer, CLI output,
   log line or record holds the token, a password or the proxy address. *Drafted on 2026-12-07, not confirmed by
   the product owner.*
9. *Removed on 2026-12-07: the install of a directory with `adapters install ./dir` (answer to question 7).*
10. *Removed on 2026-12-07: `INFRAHUB_SYNC_SOURCE_BUILDS=false` (answer to question 9).*
11. *Removed on 2026-12-07: the install of a prebuilt adapter file (decision 2 of 2026-12-05).*
12. *Removed on 2026-12-07: an adapter that extends the PyPI package `infrahub-sync-netbox`. The maintained adapters
    are not published to PyPI (decision 5 of 2026-12-05).*
13. *Removed on 2026-12-07: the build worker and the build job (decision 1 of 2026-12-05).*

---

### User Story 4 - Remove a kept version that is no longer needed (removed)

*Removed on 2026-12-07. Only the version installed most recently is active, and no version is kept for an
activation (decision 7 of 2026-12-05, answer to question 10). The expiry task removes the stored source of a version
that is not active and that no unfinished run uses (User Story 7). Whether an administrator can still remove a
version by hand is not known (see "Open Questions").* *Changed on 2026-12-08 by the product owner: an administrator
can remove a version that is not active by hand (FR-042 to FR-044, session of 2026-12-08). No user story was written
again for it.*

---

### User Story 5 - An adapter that Sync must not run is refused before it is installed (Priority: P2)

*Drafted on 2026-12-07, not confirmed by the product owner. Changed on 2026-12-07: the title named "a file".*

An administrator installs an adapter whose declaration does not admit the running Sync, or whose lock conflicts with
the libraries that Sync provides. Sync refuses it before it becomes active and names the cause. No run meets the
problem first.

**Why this priority**: installing an adapter selects code that runs on the worker with the credentials of the
source and of the destination. The journeys above must not open a way around the existing protections.

**Independent Test**: install one test project for each refusal cause in a deployment with the default settings, and
read the refusal.

**Acceptance Scenarios**:

1. **Given** a project whose `sync_versions` range does not admit the running Sync, **When** the administrator
   installs it, **Then** Sync refuses it and names the range and the running version. *Drafted on 2026-12-07, not
   confirmed by the product owner.*
2. **Given** a project that carries a library that Sync provides, or a library that requires a provided library at
   a version that the running Sync does not satisfy, **When** the administrator installs it, **Then** Sync refuses
   it and names the library and both versions. *Drafted on 2026-12-07, not confirmed by the product owner.*
3. **Given** an installed directory whose content no longer gives the digest of its manifest, **When** a run
   starts, **Then** the run does not import that directory, and the reason names the adapter version. *Drafted on
   2026-12-07, not confirmed by the product owner.*
4. **Given** an active version that does not admit the Sync version of the deployment, **When** a run starts,
   **Then** the run is refused before anything is read from the source. *Drafted on 2026-12-07, not confirmed by
   the product owner.*
5. **Given** a package that sets `source.adapter`, **When** the administrator registers it, **Then** Sync refuses it
   and names the setting.
6. **Given** a configuration version registered before this release that sets `source.adapter`, **When** its run
   starts or an install validates it, **Then** Sync refuses the run or lists the configuration as not valid, names
   the setting, and says that a new configuration version without it is needed.
7. **Given** a project whose lock names a library with no locked wheel for one of the two processor types of the
   image, **When** the administrator installs it, **Then** Sync refuses it, names the library and the processor
   type, and stores nothing (FR-101). *Drafted on 2026-12-07, not confirmed by the product owner. It replaces the
   scenario of a file built for another Python version or processor type.*
8. **Given** a package index that cannot be reached, **When** the administrator installs an adapter, **Then** the
   install is refused with the cause, nothing is stored, and the active version does not change (FR-101). *Drafted
   on 2026-12-07, not confirmed by the product owner.*
9. *Removed on 2026-12-07: an install under a reserved name (decision 8 of 2026-12-05).*
10. *Removed on 2026-12-07: a file placed in the image or in a mounted directory. The image carries no adapter
   (decision 9 of 2026-12-05).*
11. *Moved on 2026-12-07 to User Story 8: an active version that cannot run after a Sync upgrade.*

---

### User Story 6 - OpsMill releases one adapter on its own (Priority: P3)

*Drafted on 2026-12-07, not confirmed by the product owner.*

An OpsMill maintainer fixes the NetBox adapter in `opsmill/infrahub-sync-adapters` and tags `netbox/v1.5.0`. No Sync
version changes, and no other adapter is released.

**Why this priority**: it is the other half of the first journey, on the OpsMill side. The first journeys can be
shown with test repositories.

**Independent Test**: tag one adapter in `opsmill/infrahub-sync-adapters`, check that the Sync version is unchanged,
and install the adapter at that tag in a deployment of the current Sync release.

**Acceptance Scenarios**:

1. **Given** a change to one maintained adapter, **When** the maintainer releases that adapter, **Then** the tag
   `<name>/v<version>` exists in `opsmill/infrahub-sync-adapters` with the version of its declaration, and the Sync
   version and the other adapter versions are unchanged. *Drafted on 2026-12-07, not confirmed by the product
   owner.*
2. **Given** a Sync release that changes a provided library, **When** it is prepared, **Then** the release branch
   fixes `infrahub_sync/provided_libraries.json`, the maintained adapters whose lock changed are tagged again, the
   release pull request updates the list of maintained adapters, and CI refuses the release when `version_causes`
   gives a cause for a listed adapter. *Drafted on 2026-12-07, not confirmed by the product owner.*
3. *Removed on 2026-12-07: the PyPI package `infrahub-sync-<name>` (decision 5 of 2026-12-05).*
4. *Removed on 2026-12-07: the build command with no Sync API (decision 2 of 2026-12-05).*
5. *Removed on 2026-12-07: a GitHub release with the prebuilt adapter file attached (decision 2 of 2026-12-05).*

---

### User Story 7 - Sync workers have the active versions ready before a run (Priority: P2)

*Drafted on 2026-12-07, not confirmed by the product owner. New on 2026-12-07.*

An administrator installs a version. Each sync worker learns of it through a message and installs it ahead of the
runs, so that a run does not wait for the package index. The workers and the expiry task remove what is no longer
needed.

**Why this priority**: without it, the first run of each version on each worker waits for the download of its
libraries, and fails when the package index cannot be reached.

**Independent Test**: with two sync workers running, install a version and view the worker count on `adapters show`.
Stop one worker during an install, start it again, and check that it has the version ready. Install a newer version
and run the expiry task.

**Acceptance Scenarios**:

1. **Given** two sync workers listening on the product store, **When** an install commits, **Then** each worker
   receives the notification and installs the new version, with no timer. *Drafted on 2026-12-07, not confirmed by
   the product owner.*
2. **Given** a worker that is disconnected from PostgreSQL while an install commits, **When** it reconnects,
   **Then** it reads all active versions and installs the one it lacks. *Drafted on 2026-12-07, not confirmed by
   the product owner.*
3. **Given** a worker whose pre-heat of a version has not finished, **When** a run of that version starts on it,
   **Then** the run installs the version itself and goes on. *Drafted on 2026-12-07, not confirmed by the product
   owner.*
4. **Given** a worker whose pre-heat failed because the package index could not be reached, **When** a person views
   the health page or `adapters show`, **Then** it shows the last pre-heat error of that worker. *Drafted on
   2026-12-07, not confirmed by the product owner.*
5. **Given** a worker restarted with its volume kept, **When** it starts, **Then** it finds its installed versions
   ready, checks each one against its manifest, and downloads nothing for them. *Drafted on 2026-12-07, not
   confirmed by the product owner.*
6. **Given** NetBox adapter 1.5 replaced 1.4 as the active version and no running stage uses 1.4, **When** the worker
   pre-heats, **Then** it removes the installed directory of 1.4, and it never removes the directory of an active
   version or of a version that a running stage leases. *Drafted on 2026-12-07, not confirmed by the product owner.*
7. **Given** 1.4 is not active and no unfinished run uses it, **When** the expiry task runs, **Then** the stored
   source of 1.4 is removed, and the version row, the history entries and the records of earlier runs stay.
   *Drafted on 2026-12-07, not confirmed by the product owner.*

---

### User Story 8 - A Sync upgrade replaces the maintained adapters that cannot run (Priority: P2)

*Drafted on 2026-12-07, not confirmed by the product owner. New on 2026-12-07.*

A team upgrades Sync to a release that provides a newer version of a library. The active NetBox adapter, installed
from `opsmill/infrahub-sync-adapters`, cannot run under it. At the start, Sync installs the NetBox adapter at the
commit that the list of the release names.

**Why this priority**: the image no longer carries adapters, so without it a Sync upgrade can leave every run of a
maintained adapter refused until an administrator acts.

**Independent Test**: in a deployment with the NetBox adapter active from the official address and a test adapter
named `netbox` active from a fork in a second deployment, upgrade to a release whose provided libraries refuse both
versions, and view the adapter list and the history.

**Acceptance Scenarios**:

1. **Given** NetBox adapter 1.5, installed from the official address and directory that the list names, and a Sync
   release under which `version_causes` gives a cause for 1.5, **When** the deployment starts, **Then** the start
   installs the NetBox adapter at the commit that the list names, validates and warns as an install does, and the
   history entry gives the actor `start`. *Drafted on 2026-12-07, not confirmed by the product owner.*
2. **Given** an active version of `netbox` installed from a fork, **When** the deployment starts with a release under
   which it cannot run, **Then** the start does not replace it, the adapter list and the health page show its
   cause, and its runs are refused with their cause until an administrator installs a version that can run.
   *Drafted on 2026-12-07, not confirmed by the product owner.*
3. **Given** an active version that can run under the new release, **When** the deployment starts, **Then** the
   start does not change it, even when the list names a newer version. *Drafted on 2026-12-07, not confirmed by the
   product owner.*
4. **Given** a tag of the list that was moved to another commit, **When** the start installs the listed version,
   **Then** it fetches the commit SHA that the list names, and the tag is recorded for display only. *Drafted on
   2026-12-07, not confirmed by the product owner.*

---

### User Story 9 - Verify and apply a plan with the Infrahub adapter that planned it (Priority: P2)

*Drafted on 2026-12-07, not confirmed by the product owner. New on 2026-12-07.*

An operator reviews a plan, and an administrator installs a newer Infrahub adapter before the plan is applied. The
apply writes with the Infrahub adapter version that the plan recorded, so the code that writes is the code that
planned.

**Why this priority**: the Infrahub adapter leaves the Sync package, and verify, apply and resume now load adapter
code.

**Independent Test**: build a plan, install a newer Infrahub adapter version, then verify and apply the plan, and
view the Infrahub adapter version on each stage.

**Acceptance Scenarios**:

1. **Given** a plan built with Infrahub adapter 1.0 and an install of 1.1 after it, **When** the operator runs
   `verify` and `apply`, **Then** both load 1.0, and the run records 1.0. *Drafted on 2026-12-07, not confirmed by
   the product owner.*
2. **Given** that plan is not finished, **When** the expiry task runs, **Then** the stored source of 1.0 stays.
   *Drafted on 2026-12-07, not confirmed by the product owner.*
3. **Given** a plan whose Infrahub adapter version cannot run under the current Sync after an upgrade, **When** the
   operator applies it, **Then** apply is refused, and the message says that a new plan is needed. *Drafted on
   2026-12-07, not confirmed by the product owner.*
4. **Given** an install of a newer Infrahub adapter, **When** a person opens the branch review of a run in the Sync
   API, **Then** the Sync API has installed that version as a sync worker does. *Drafted on 2026-12-07, not
   confirmed by the product owner.*

### Edge Cases

*Rewritten on 2026-12-07. Each case below was drafted on 2026-12-07 and was not confirmed by the product owner,
except where it says "kept".*

- Two runs at the same time use two adapters that carry different versions of the same library. Each run has its
  own process, so each uses its own. (Kept.)
- A Sync upgrade changes the version of a provided library, and the active version no longer runs under it. The
  start installs the listed version when the active version came from the official address and the listed
  directory (FR-032). Otherwise the start reports the active version (FR-034), and its runs are refused with their
  cause.
- `peeringmanager` and `webex` are built on `genericrestapi`. All three are members of the workspace of
  `opsmill/infrahub-sync-adapters`, and an install copies the members that an adapter uses (FR-005). The workspace
  is set up outside this specification ([`brief-adapters-workspace.md`](./brief-adapters-workspace.md)).
- The IP Fabric vendor client needs 15 libraries that Sync does not provide. Some contain compiled code, and one
  (`urllib3-future`) comes from another package index than the public one. How a sync worker reads that index is
  not known (see "Open Questions").
- The Microsoft Graph adapter needs the Azure and Microsoft Graph clients, which no extra of the Sync package
  lists. (Kept.) How long its first install takes through a proxy is not known.
- The source of an install, with the workspace files and members it uses, is larger than the size limit. The
  install refuses it, names the limit, and stores nothing.
- The same adapter name and version is installed twice. With the same checksum, the version becomes active again,
  and its source is stored again when it was removed. With another checksum, Sync refuses it with
  `409 adapter-version-exists` (FR-014).
- An install is interrupted. The stored source, the version row, the history entry and the notification are in
  one transaction, so either all of them are written or none is, and the active version stays as it was.
- A run is in progress while an install changes the active version. The run already loaded its copy and ends as it
  would have. (Kept.)
- A run waits to start while an install changes the active version. It uses the version that is active when the
  run starts, and records it. Verify, apply and resume use the Infrahub adapter version that the plan recorded
  (FR-093).
- A person starts a run of an earlier configuration version after an install, or changes a schedule to name one.
  That version has no recorded validation with the active version, so the run or the schedule change validates it
  first (FR-026a, FR-026b). (Kept.)
- A run is refused for its adapter several times in a row on a schedule. Such a refusal does not count toward the
  stop of the schedule (spec 021, FR-032), and the schedule shows that its runs are refused for their adapter; it
  says that it waits for an install only when an install repairs the cause (FR-026c). A schedule that was stopped
  for another reason stays stopped after an install (FR-041a).
- A configuration source names `infrahub` or `genericrestapi`. Both are installed adapters, so the run records their
  version as for any other adapter (FR-022b).
- The directory of installed versions is on a mount with the option `noexec`. The worker refuses the run with
  `adapter-unpack-dir-noexec` before it installs (FR-030a).
- The worker cannot write the directory of installed versions, for example because the volume is full. The run is
  refused with `adapter-unpack-dir-error`, which names a condition of the deployment (FR-030d).
- A worker starts a run and cannot reach PostgreSQL. The run is refused before any read, as it is today when the
  product store is unreachable.
- A package index or a mirror serves a PEP 658 metadata file whose requirements differ from the METADATA of the
  wheel that the lock pins. The install stores the requirements of the metadata file, and each worker that installs
  the version finds the difference, refuses the version, and reports it as a pre-heat error (FR-102).
- The Sync API cannot reach the package index during an install. The install is refused, because the Sync API reads
  the metadata of each locked wheel there (FR-101), and the active version does not change.
- A worker cannot reach the package index or its proxy, and the version of a run is not installed on it. Pre-heat
  records the error, and the run fails when it installs on demand. The active version does not change.
- A sync worker misses a notification because it is disconnected. It reads all active versions when it reconnects
  (FR-094).
- The product store is SQLite. A worker reads the active versions at its start only, so it installs a new version
  at its next start or at the first run that needs it (FR-094).
- A tag of `opsmill/infrahub-sync-adapters` is moved to another commit. A start fetches the commit SHA that the list
  names, so what it installs does not change (FR-032a).
- An administrator installs an adapter named `netbox` from a fork. The migration never replaces it (FR-032).
- `configs convert` runs on the user's computer. It reads the declaration from the Sync API. *Changed on
  2026-12-07: it could read an adapter file.*
- A configuration names an adapter that has no active version. Registration of the configuration is refused with
  `missing-adapter`. (Kept.)
- A worker sets `HTTPS_PROXY`, and `NO_PROXY` does not name a host that the worker or a run must reach directly.
  Python clients that read the proxy variables then send those requests through the proxy too: the requests of the
  worker to the Sync API, the product store and the orchestrator, and, because a run inherits the worker's
  environment, the requests of an adapter to the sources and destinations of a sync. The Sync API reads the proxy
  variables too, for `git` and for the install of the Infrahub adapter. Which clients of Sync and of the adapters
  read the variables is not known. The operator documentation says that `NO_PROXY` names those hosts (FR-080).
- The netrc file of a package index password is mounted on `sync-worker` and on the Sync API. Any installed adapter
  on a sync worker can read it, as it can already read the worker token and the database address, and the Infrahub
  adapter in the Sync API can read it too (FR-068, FR-092).
- *Removed on 2026-12-07: a development image built again from changed source. The image carries no adapter.*
- *Removed on 2026-12-07: the edge cases of the build job, the build worker, its settings,
  `INFRAHUB_SYNC_SOURCE_BUILDS` and the activation (decisions 1, 2 and 7 of 2026-12-05, answer to question 9).*
- *Removed on 2026-12-07: the deletion of an adapter source while a build job of it runs. Whether an adapter source
  that an active version names can be deleted is not known (see "Open Questions").*

## Requirements *(mandatory)*

### Functional Requirements

Rewritten on 2026-12-07 for the sessions of 2026-12-05 and 2026-12-07. A requirement marked "Changed on 2026-12-07"
or "Removed on 2026-12-07" keeps its identifier, because [`tasks.md`](./tasks.md) and other files refer to it.
FR-091 to FR-100 are new.

#### What an adapter is after this change

- **FR-001**: Each maintained adapter, the Infrahub adapter and `genericrestapi` included, MUST be its own project in
  `opsmill/infrahub-sync-adapters`, with its own version. Its version MUST be independent of the Sync version and of
  the other adapters. *Changed on 2026-11-30 (second): `genericrestapi` is part of the Sync package (FR-076).* *Changed
  on 2026-12-07: the projects were under `adapters/<name>/` of this repository, and `genericrestapi` was part of the
  Sync package (decision 5 of 2026-12-05, answers to questions 6 and 8).*
- **FR-002**: The whole Infrahub module MUST leave the Sync package and become a project of
  `opsmill/infrahub-sync-adapters`, "for now". This covers four uses:
    - `PeerResolver`, used by the write surface of verify, apply and resume (`infrahub_sync/plan/write_surface.py`);
    - the SDK configuration and endpoint resolution, used by branch review in the Sync API
      (`infrahub_sync/service/branch_review.py`);
    - `InfrahubAdapter`, used by the Sync engine (`infrahub_sync/potenda/__init__.py`);
    - the destination module named by the runtime schema (`infrahub_sync/runtime_schema/worker.py`).

  It MUST declare its capabilities in the same format as the other adapters. *Changed on 2026-12-07: it stayed in
  the Sync package (answer to the question on how much of the Infrahub module moves).*
- **FR-003**: The names in a configuration MUST stay as they are today, including `ipfabricsync` and
  `slurpitsync`.
- **FR-004**: The Sync package and the Sync image MUST NOT depend on any vendor client and MUST carry no adapter. The
  lock of an adapter MUST name every third-party library that the adapter needs and that is not a provided library.
  *Changed on 2026-12-07: an adapter file contained those libraries (decisions 2 and 9 of 2026-12-05).*
- **FR-005**: The modules that several adapters share and that the Sync package holds MUST stay available to every
  adapter as part of what Sync provides. An adapter that is built on another maintained adapter, such as
  `peeringmanager` and `webex` on `genericrestapi`, MUST take it as a member of the workspace of
  `opsmill/infrahub-sync-adapters`, which the install copies as files. The rule that admits a workspace member in a
  lock is set outside this specification, in [`brief-adapters-workspace.md`](./brief-adapters-workspace.md).
  *Changed on 2026-12-07: `genericrestapi` was provided by Sync, and another adapter came from the package index
  (answers to questions 8 and 19).*
- **FR-006**: Sync MUST publish, for each Sync release, the list of provided libraries and their versions
  (`infrahub_sync/provided_libraries.json`).

#### The capability declaration

- **FR-007**: The directory of an adapter MUST contain one capability declaration as data,
  `infrahub-sync-adapter.json`. It MUST state: the adapter name, the roles, the settings a configuration may use, the
  settings that hold a credential and how each maps to a stored credential, whether the adapter supports incremental
  reads, the adapter version, the Sync versions the adapter supports (`sync_versions`), and the format version of the
  declaration. It MUST also state every other fact about the adapter that the Sync package held in a table, so that
  the Sync package names no maintained adapter. *Changed on 2026-12-07: the declaration was inside an adapter file.*
- **FR-008**: Sync MUST read a declaration without importing or running any code from the stored source or the
  installed directory. *Changed on 2026-12-07: it named the adapter file.*
- **FR-009**: The check that mapping endpoints are relative, which `genericrestapi` and `peeringmanager` applied
  through a Python function, MUST become a rule that the declaration states as data and that Sync applies.
  A declaration MUST NOT carry code.
- **FR-010**: Every maintained adapter MUST have a declaration, a documentation page and an example,
  including `webex` and `msgraphsync`. Their declarations are new facts, so FR-012 does not apply to them.
- **FR-011**: The declaration of the Infrahub adapter MUST state the role `destination`. The declaration of every
  other adapter MUST state the role `source` only, and Sync MUST refuse another adapter whose declaration states the
  role `destination`. How Sync recognises the Infrahub adapter, by its name or by its address and directory, is not
  known. *Changed on 2026-12-07: every installed adapter was a source adapter (answer to question 6).*
- **FR-012**: Validation of a configuration MUST give the same findings for a maintained adapter as it gave
  from the fixed table, for the same package.

#### Installing an adapter version

- **FR-013**: An administrator MUST be able to install an adapter version through the Sync API and through the
  CLI, from an adapter source only (FR-061). Sync MUST record the adapter name, the version, the checksum of the
  stored source, the SHA-256 of the lock, the declaration, the adapter source and its address, the tag or commit that
  the request named, the directory, the commit SHA, the account and the time. *Changed on 2026-12-07: an install
  could take a source archive or a prebuilt adapter file, and stored a file in the object store (decision 2 of
  2026-12-05, answer to question 7).*
- **FR-014**: A name and version MUST keep one checksum. An install of the same name and version with the same
  checksum MUST make it the active version again, and MUST store its source again when the source was removed. An
  install of the same name and version with another checksum MUST be refused with `409 adapter-version-exists`.
  *Changed on 2026-12-07: an install of the same checksum stored no file and did not change the active version
  (answer to question 10).*
- **FR-015**: Sync MUST refuse an install, name the cause, and make no version active, when:
    - the declaration is missing, cannot be read, or has a format version that this Sync release does not read;
    - the running Sync is outside the `sync_versions` range of the declaration;
    - a library that the adapter carries requires a library that Sync provides, at a version that the running Sync
      does not satisfy;
    - the adapter carries a library that Sync provides;
    - a library that the adapter carries requires a library that Sync does not provide and that the adapter does not
      carry (`adapter-library-missing`);
    - the project has no `uv.lock`, or its lock takes a library from a source that FR-075 refuses;
    - the stored source would be larger than the size limit (FR-091);
    - the source contains a module with the name of a module that Sync or a provided library has;
    - the package of the adapter holds compiled code (FR-067);
    - a locked file does not exist on the package index for one of the two processor types, its metadata file does
      not match the hash that the index gives for it, a downloaded wheel does not match the hash of the lock, or the
      package index cannot be reached (FR-101).

  *Changed on 2026-12-07: the checks applied to an adapter file and named the platform of the file, a reserved name and
  the size of the file. The first three cases of the library check are from the answer to question 21, and the fourth,
  `adapter-library-missing`, from the code; the check of the locked files from the answer on the version ranges of
  locked libraries. One point is not known: whether the check of an adapter file for content that would run or be
  imported without the adapter asking for it, or for a file that no carried library and no part of the adapter accounts
  for, applies to an installed directory.*
- **FR-016**: Any account MUST be able to list the adapters and view one adapter version with its declaration.
  The list and the adapter page MUST show:
    - the active version of each adapter, the account that installed it or `start`, and its source: the adapter
      source, the address, the tag or commit, the directory and the commit SHA;
    - for each version, the number of sync workers that have it ready (FR-095);
    - a pending install or migration, with its cause (FR-097);
    - the configurations whose source names the adapter.

  *Changed on 2026-12-07: the origin could be "from the Sync image", a source archive or a prebuilt file, and the
  list showed kept versions (answers to questions 7, 11 and 13).*

#### Who may act

- **FR-017**: Only an account with the `manage-adapters` permission, which administrators have, MUST be able to
  install an adapter version or manage an adapter source. A deployment that allows no install gives no account that
  permission. *Changed on 2026-12-02 (second session): the package index setting is removed; the deployment sets the
  build network of the build worker (FR-068).* *Changed on 2026-12-07: the activation and the removal of a kept version
  are removed (decision 7 of 2026-12-05, answers to questions 9 and 10).*
- **FR-018**: *Removed on 2026-11-30 (decision F): Sync no longer verifies a signature of OpsMill.*
- **FR-019**: *Removed on 2026-11-30 (decision F): the setting that allowed files without a signature,
  `INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS`, is removed.*
- **FR-020**: *Removed on 2026-12-07: reserved names are removed (decision 8 of 2026-12-05). The migration recognises
  a maintained adapter by the address and the directory of its active version (FR-032).*
- **FR-021**: Each install, by an account, by bootstrap or by the migration, each removal of a stored source by the
  expiry task (FR-096), each change of an adapter source, and each refusal of one of these actions, MUST be written
  to the audit record with the actor, and for an adapter version with the adapter name, the version and the
  checksum. An install by an account MAY carry a reason given by the administrator; when it carries one, the audit
  record holds it. No audit record holds a token or a password. *Changed on 2026-12-08 by the product owner: the
  reason was required, and is now optional.* *Changed on 2026-12-02 (second session): the changes of the
  package index setting are removed with the setting.* *Changed on 2026-12-07: the activation, the removal of a kept
  version and the automatic removal of a file are removed (answers to questions 10 and 14).*

#### Configurations and runs

- **FR-022**: A configuration MUST name an adapter through its source, and MUST NOT name an adapter version. A
  configuration version MUST be validated with the active version of the adapter that its source names when it is
  registered, and MUST be refused when there is an error finding. A new configuration version MAY name another
  adapter than the earlier one.
- **FR-022a**: Sync MUST record each adapter version that a configuration version was validated with.
- **FR-022b**: A source that names `infrahub` or `genericrestapi` MUST use the active version of that installed
  adapter, and Sync MUST record and load it as for any other adapter. *Changed on 2026-12-07: both adapters were
  part of the Sync package, and no version was recorded (answers to questions 6 and 8).*
- **FR-023**: Each run that loads an installed adapter, the Infrahub adapter included, MUST record the adapter name,
  the version, the commit SHA and the SHA-256 of the lock it used, and `runs show` MUST display them. *Changed on
  2026-12-07: a run recorded the checksum of an adapter file, and the Infrahub adapter was not recorded (answers to
  the questions on the Infrahub adapter and on the removal of the stored source).*
- **FR-024**: Sync MUST refuse to register or validate a package that sets `source.adapter` or
  `destination.adapter`, with a finding that names the setting.
- **FR-024a**: A configuration version registered before this release that sets one of them MUST stay readable.
  Sync MUST refuse its runs before any read, and an install MUST list its configuration as not valid, with the same
  finding and with the statement that a new configuration version without the setting is needed. *Changed on
  2026-12-07: an activation is removed.*
- **FR-025**: A package that names an adapter with no active version MUST be refused at registration with the
  `missing-adapter` finding, and the caller MUST be able to read that finding.

#### Loading an adapter for a run

- **FR-026**: The process of a plan or sync stage MUST load only the version of its source adapter, and of the
  Infrahub adapter, that is active when the run starts, and only when the configuration version of the run was
  validated with that source adapter version. Verify, apply and resume MUST load the Infrahub adapter version that
  the plan recorded (FR-093). *Changed on 2026-12-07: the Infrahub adapter was part of the Sync package.*
- **FR-026a**: When no such validation is recorded, the run MUST validate its configuration version against the
  declaration of the active version before it loads the adapter. It MUST record a validation with no error
  finding and go on, and it MUST be refused before any read with `adapter-version-not-validated` when there is
  one. The refusal is per configuration version. It MUST write nothing, MUST name the code and the location of
  each finding, and MUST NOT carry a value of a setting. Its hint MUST name `configs version` and
  `schedules change`.
- **FR-026b**: Creating a schedule, or changing the configuration version that a schedule names, MUST validate
  that configuration version with the active version of its adapter, and MUST be refused with the findings when
  there is an error finding.
- **FR-026c**: No run that is refused for its adapter MUST count toward the failed runs that stop a schedule
  (spec 021, FR-032). The run MUST still appear in the run list with its reason. While the runs of a schedule are
  refused for this reason, the schedule MUST show it, with the name of the configuration and the cause code. When
  an install repairs the cause (the repair list of the code), the schedule MUST say that it waits for an install;
  for any other cause, including `adapter-version-not-validated`, it MUST NOT suggest one. *Changed on 2026-12-07:
  an activation could repair the cause.*
- **FR-027**: Before any read from the source, and before the process holds a credential of the source, the
  process of a run MUST verify that the adapter version admits this Sync version and that this Sync release still
  satisfies the libraries that the adapter requires (the four cases of FR-015), from the requirements that the
  install stored for each locked library (FR-101), and MUST compute the digest of
  the installed directory and compare it with the manifest of FR-030c. On a failure the run MUST be refused, and
  the reason MUST name the adapter version and the cause. *Changed on 2026-12-07: a run verified the checksum and the
  platform of an adapter file (answer to question 4).*
- **FR-028**: The adapter of one run MUST NOT be visible to another run. Two runs at the same time MUST be able
  to use adapters that carry different versions of the same library.
- **FR-029**: The adapter MUST NOT be delivered through Prefect. The rule that the worker admits only the fixed
  service command, and trusts no data of the Prefect server, MUST stay as it is.
- **FR-030**: A run and the pre-heat MUST NOT contact Git. A run whose version is installed and matches its manifest
  MUST NOT need a package index. A run whose version is not installed on its worker MUST install it from the stored
  source and the package index (FR-094). *Changed on 2026-12-07: loading never needed a package index (answer to
  question 2, decision 11 of 2026-12-05).*
- **FR-030a**: The sync worker MUST keep its installed versions and the `uv` cache on one disk volume that allows the
  execution of compiled libraries: a named volume in the release Compose file, and an `emptyDir` or a persistent
  volume in Kubernetes. The volume replaces the memory-backed mount of 512 MiB. Before it installs a version, the
  worker MUST check that the directory allows loading compiled code. When it does not, the run MUST be refused with
  `adapter-unpack-dir-noexec` before anything is written, and the message MUST name the setting of that directory.
  Whether that setting keeps the name `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` is not known. *Changed on 2026-12-07 (answer
  to question 13).*
- **FR-030b**: For each run that loads an installed adapter, the worker MUST log one line with the time of each
  loading step that completed: the install, when the run installed the version itself, the check of the digest, and
  the import. The line MUST say whether the version was ready before the run. A refused run MUST also log the line,
  with the steps that completed and the cause code. A stored package that sets `source.adapter` is refused before
  any loading step starts (FR-024a), and logs no line. The line MUST NOT hold a value of a setting, a file name or
  content of the source. *Changed on 2026-12-07: the steps were read, hash, unpack and import of an adapter file.*
- **FR-030c**: The worker MUST build the directory of a version in a scratch location from verified inputs: the
  stored source, checked against its SHA-256 in PostgreSQL, and each wheel, checked by `uv --require-hashes` against
  the lock. It MUST then compute the digest of the directory, write it to a manifest next to the directory, and
  publish both by atomic rename. Before the import, each run MUST compute the digest of the directory again and
  compare it with the manifest. The check MUST work on any processor type. A run that finds a difference MUST NOT
  import the directory. The check finds a partial, stopped or damaged directory; it does not protect against an
  installed adapter that rewrites both the directory and the manifest. The pre-heat MUST remove only versions that
  are no longer active and that no running stage leases, and MUST NOT remove an active version. *Changed on
  2026-12-07: a run compared an unpacked copy with the adapter file, and copies were removed by size (answers to
  questions 4 and 13). What a run does after it finds a difference, and whether a limit on the size of the volume
  stays, are not known.*
- **FR-030d**: A disk error while the worker writes, reads or removes in the directory of installed versions MUST
  refuse the run with `adapter-unpack-dir-error`. That cause names a condition of the deployment: it MUST NOT be in
  the repair list of FR-026c (decision 3). *Changed on 2026-12-07: it named the unpack directory.*
- **FR-030e**: A stored declaration that the process of a run cannot read MUST refuse the run with
  `adapter-declaration-unreadable`, which MUST be in the repair list of FR-026c (decision 3).
- **FR-030f**: A store error, a database error or an internal Sync error during the loading step MUST stay an
  ordinary failure with no adapter cause code. Its failure record and the run log MUST hold the class of the
  error and MUST NOT hold its message (decision 3).

#### A new deployment, a start and the migration

- **FR-031**: On a new deployment, bootstrap MUST register `opsmill/infrahub-sync-adapters` as an adapter source, and
  MUST then install the Infrahub adapter at the commit that the list of FR-032a names, with no action from the
  administrator. Until that install succeeds, the deployment MUST refuse every plan and sync with the cause (FR-097).
  *Changed on 2026-12-07: a new deployment had one active version of each maintained adapter, from the image, with
  no internet access (answer to question 6, decision 4 of 2026-12-05).*
- **FR-032**: At each start, for each adapter of the list of FR-032a, when its active version was installed from the
  official repository address and from the directory that the list names, and `version_causes`
  (`infrahub_sync/service/adapter_health.py`) gives a cause for it under this Sync release, the start MUST install
  the version that the list names, validate and warn as an install does (FR-052, FR-053), and record the install in
  the history with the actor `start`. The start MUST NOT replace an adapter whose active version came from another
  address or directory, a fork included, and MUST NOT change an active version that can run. *Changed on 2026-12-07:
  the start installed or added the version that the image carried, and added kept versions (decisions 9 and 14 of
  2026-12-05, answer to question 17).*
- **FR-032a**: The list of maintained adapters MUST be a data file in the Sync Python package, so Sync installed with
  `pip` carries it too. It replaces `/opt/infrahub-sync/image_adapters.json`. For each maintained adapter it MUST
  give:
    - the name;
    - the repository address;
    - the directory;
    - the tag;
    - the full commit SHA.

  A start MUST fetch by commit SHA. The tag is recorded for display only. *Changed on 2026-12-07: a start installed
  the files that the list of the image build named (answers to questions 5 and 18).*
- **FR-033**: *Removed on 2026-11-30 (decision A): every configuration uses the active version of its adapter, so
  no configuration "uses no adapter version".*
- **FR-034**: At each start, Sync MUST report:
    - each active version that cannot run under this Sync release, with the number of configurations whose
      source names the adapter;
    - each pending install or migration, with its cause (FR-097);
    - the configurations that are not valid with the active version of their adapter.

  *Changed on 2026-12-07: the report of a newer maintained version kept by a start is removed. Whether Sync reports
  that the list names a newer version than an active version that can run is not known.*
- **FR-034a**: `GET /api/health` MUST report the facts of FR-034, the number of workers that have each version
  ready, and the last pre-heat error of each worker (FR-095), as its `adapters` check. Without sign-in it MUST show
  only the status and the counts; with sign-in it MUST add the adapter names, the versions and the cause codes. It
  MUST NOT show the identifier or the name of a configuration (decision 5). *Changed on 2026-12-07 (answers to
  questions 11 and 13).*

#### Moving configurations to another adapter version (removed)

- **FR-035**: *Removed on 2026-11-30 (decision A): there is no move. An install (FR-051 to FR-055) changes the active
  version for every configuration.*
- **FR-036**: *Removed on 2026-11-30: replaced by FR-052, which validates the same configuration versions.*
- **FR-037**: *Removed on 2026-11-30: no configuration holds an adapter version.*
- **FR-038**: *Removed on 2026-11-30: replaced by the activation (FR-056), itself removed on 2026-12-07.*
- **FR-039**: *Removed on 2026-11-30: replaced by the warning of FR-053.*
- **FR-039a**: *Removed on 2026-11-30: replaced by FR-055 (`--check`).*
- **FR-040**: *Removed on 2026-11-30: an install changes the adapter of every configuration (decision A).*
- **FR-041**: *Removed on 2026-11-30: there is no move to start again.*
- **FR-041a**: An install, by an account or by the migration, MUST NOT start a stopped schedule again. Starting it is
  an action of the administrator. *Changed on 2026-12-07: an activation is removed.*

#### Removing a stored source

- **FR-042**: An administrator MUST be able to remove any adapter version that is not the active version, with an
  optional reason, with `infrahub-sync adapters remove NAME VERSION` or `DELETE /api/adapters/{name}/versions/{version}`. The
  removal MUST remove the stored source and mark the version removed, as the expiry task does (FR-096), and its event
  `adapter.removed` MUST name the account, and the reason when one is given. A saved plan that is not applied, or a run that is not
  finished, MUST NOT stop the removal. A later verify, apply or resume of a plan of that version MUST be refused with
  `adapter-version-removed`, and the message MUST say that a new plan is needed. A stage that runs at that moment
  MUST keep its installed directory and finish; the workers remove the directory later, as for any inactive version.
  *Removed on 2026-12-07 (no version is kept for an activation, decision 7 of 2026-12-05); restored on 2026-12-08 by
  the product owner, as a removal by hand. Changed on 2026-12-08 by the product owner: the reason is optional.*
- **FR-043**: A removal of the active version MUST be refused with `409 adapter-version-active`, and nothing MUST
  change. The message MUST name `adapters install`, which makes another version active. *Changed on 2026-12-07: the
  message named `adapters activate`, which is removed. Changed on 2026-12-08 by the product owner: the refusal
  stays.*
- **FR-044**: After the expiry task or an administrator removes a stored source, earlier runs MUST still show the
  adapter name, the version, the commit SHA and the SHA-256 of the lock, earlier configuration versions MUST still
  show the adapter name and version they were validated with, and the history MUST still show the entries that name
  the version. *Changed on 2026-12-07: it followed the removal of a kept file by an administrator. Changed on
  2026-12-08 by the product owner: it also follows a removal by an administrator.*

#### Releasing an adapter

- **FR-045**: *Removed on 2026-12-07: `infrahub-sync adapters build` is removed (decision 2 of 2026-12-05).*
- **FR-046**: *Removed on 2026-12-07: the build command is removed (decision 2 of 2026-12-05).*
- **FR-047**: Releasing one maintained adapter MUST NOT change the Sync version or release another adapter. It MUST
  produce the tag `<name>/v<version>` of `opsmill/infrahub-sync-adapters`, where the version is the version of the
  declaration, for example `netbox/v1.2.0`. Administrators install it from an adapter source at that tag. *Changed
  on 2026-12-07: a release produced a tag of this repository, a PyPI package and a GitHub release with prebuilt files
  (decisions 2 and 5 of 2026-12-05, answer to question 15). The release workflow is in
  `opsmill/infrahub-sync-adapters`.*
- **FR-048**: Every other adapter command (install, remove, list, show, history, sources) MUST be a Sync API client
  command, as every other CLI command is. *Changed on 2026-12-02 (second session): the package index commands are
  removed.* *Changed on 2026-12-07: `activate` and `build` are removed (decisions 2 and 7 of 2026-12-05).* *Changed on
  2026-12-08 by the product owner: `remove` stays.*
- **FR-048a**: Each adapter project MUST declare Python 3.11 to 3.13. The lock of the maintained adapters MUST hold
  each library that Sync provides at the version of `infrahub_sync/provided_libraries.json`. A workflow of
  `opsmill/infrahub-sync-adapters` writes it (FR-098). *Changed on 2026-12-07: `invoke adapters.lock` wrote one lock
  for each project of this repository (answer to question 21).*

#### One active version and the install

- **FR-051**: Each adapter that has an installed version MUST have exactly one active version: the version installed
  most recently, by an account, by bootstrap or by the migration, even when its number is lower. Every plan or sync
  of a configuration whose source names the adapter MUST load the version that is active when the run starts
  (FR-026). An administrator goes back to an earlier version by installing its tag. *Changed on 2026-12-07 (decision
  7 of 2026-12-05, answer to question 10).*
- **FR-052**: An install MUST validate, with the declaration of the new version, the latest configuration version
  of every configuration whose source names the adapter, and each configuration version that a schedule that is
  not deleted names. It MUST record each validation that has no error finding (FR-022a).
- **FR-053**: When the install passes the checks of FR-015, it MUST make the new version active whatever the
  findings of FR-052, and its answer MUST warn with each configuration that is not valid with the new version: the
  configuration, the configuration versions that are not valid, the schedules that name them, and the findings. A
  finding MUST NOT hold a value of a setting. *Changed on 2026-12-07: it named the checks of an adapter file.*
- **FR-054**: A run of a configuration version that is not valid with the active version MUST be refused as FR-026a
  states, until a configuration version that is valid with it is registered and, when a schedule names the
  earlier version, the schedule is changed to name the new one. The administrator MUST NOT need any adapter action
  for this.
- **FR-055**: `--check` on an install MUST report the same warning as FR-053, MUST change no active version, and
  MUST store no version, no source and no history entry. *Changed on 2026-12-02 (second session): the first session of
  2026-12-02 let a check run with the value `none` of the package index setting, which is removed.* *Changed on
  2026-12-07: the activation, the source archive, the prebuilt file, the job of a check and prebuilt-only mode are
  removed. The sessions do not say whether `--check` stays, or whether it fetches the whole source and runs every check
  of FR-015.*
- **FR-056**: *Removed on 2026-12-07: `adapters activate` is removed. An earlier version is made active again by an
  install of its tag (decision 7 of 2026-12-05, answer to question 10).*

#### History

- **FR-057**: Sync MUST record each install in the history of the adapter: an install by an account, by bootstrap
  and by the migration. Each entry MUST give the actor (the account, or `start` for bootstrap and the migration),
  the version, the time, the reason, the adapter source and its address, the tag or commit that the request named,
  the directory, the commit SHA and the checksum. A history entry MUST NOT be changed or removed, also after the
  stored source of its version is removed. *Changed on 2026-12-07: the activation and the `file` and `image` source
  kinds are removed (answer to question 14).* *Changed on 2026-12-08 by the product owner: the reason is optional;
  an entry of an install without a reason has an empty reason.*
- **FR-058**: *Removed on 2026-12-07: the five kept files of each adapter. The expiry task removes stored sources
  (FR-096), and the pre-heat removes installed directories (FR-030c).*
- **FR-059**: Any account MUST be able to view the history of an adapter.

#### Installing from Git

- **FR-060**: *Removed on 2026-12-07: `infrahub-sync adapters install DIRECTORY`, the upload routes and the source
  archive are removed (answer to question 7).*
- **FR-061**: An install MUST name an adapter source (FR-072), a tag or a full commit, and a directory of the
  repository. The request MUST NOT carry a token. SSH is not supported in 3.0 (decision J). Every installed version
  MUST have a commit SHA and a repository address. *Changed on 2026-12-07: the directory was optional, and a source
  archive and a prebuilt file were other ways to install (answer to question 7).*
- **FR-062**: The Sync API MUST fetch the source from Git during the install request, once for each version, check
  it, and store it with the version row and the history entry in one transaction (FR-091). The install MUST NOT use
  a job, a claim or a worker route. `infrahub-sync adapters install` MUST print the result of the install, including
  the warning of FR-053. *Changed on 2026-12-07: the Sync API stored the source and a build worker built it as a
  build job (decision 1 of 2026-12-05, answer to question 2).*
- **FR-063**: *Removed on 2026-12-07: the install of a prebuilt adapter file (decision 2 of 2026-12-05).*

#### The install of a version on a worker

- **FR-064**: No code of the adapter project or of a library MUST run during the fetch, the install of a version on a
  worker or in the Sync API, or the pre-heat: no build backend, no import of a module of the project or of a
  library, and no script (decision D). The first import of the adapter happens in a run, after the checks of FR-027.
  *Changed on 2026-12-07: the rule applied to the build (decisions 1 and 2 of 2026-12-05).*
- **FR-065**: The install of a version on a worker MUST take each library that the lock records for the platform of
  the worker from a wheel, checked by `uv --require-hashes` against the SHA-256 that the lock records, from the
  package index or the proxy of the sync workers (FR-068). A library that the package index holds only as a source
  distribution MUST make the install request fail, before anything is stored, with a message that names the library
  (FR-101). *Changed on 2026-12-07: a build job downloaded the wheels with the build network settings (answers to the
  question on the alpha branch and to the question on the version ranges of locked libraries).*
- **FR-066**: A project MUST NOT be able to add a package index or a file location to an install on a worker. The
  install MUST NOT read `[tool.uv]` tables or `uv.toml` of the project. *Changed on 2026-12-02 (second session): it
  named the additional indexes of the package index setting.* *Changed on 2026-12-07: the message named
  `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS`, which is removed. How a sync worker reads the index that the lock of
  `ipfabricsync` names is not known.*
- **FR-067**: An install MUST copy the code of the adapter, and of the workspace members it uses, as files, and MUST
  NOT run the build backend that `pyproject.toml` names. An adapter whose own package holds compiled code is not
  supported in 3.0, and the install MUST refuse it. *Changed on 2026-12-07: the build copied the files, and a
  prebuilt file was refused on the same rule (answer to question 19).*
- **FR-067a**: *Removed on 2026-12-07: the build process and its empty environment (decision 1 of 2026-12-05).*
- **FR-067b**: *Removed on 2026-12-07: the adapter file that a build job produced (decisions 1 and 2 of 2026-12-05).
  A run checks its installed directory against its manifest (FR-030c).*
- **FR-073**: Each `uv` process that installs a version, on a sync worker or in the Sync API, and each `git` process
  of the Sync API that reads an adapter source, MUST start with an environment built for it, which holds only the
  certificates and the proxy values of FR-073a and nothing else of the environment of the service. A credential
  MAY be in that environment only for the one process that needs it: the user name and the password of the package
  index for the `uv` process that reads it, and the token of the adapter source for the `git` processes of the Sync
  API that read it. The output of `uv` and `git` MUST be redacted of them, and a credential and a proxy address MUST
  NOT be in a log or a record. *Changed on 2026-12-02 (second session): the indexes come from the worker's settings in
  place of the package index setting, and the environments of `uv` and `git` hold the proxy values.* *Changed on
  2026-12-07: it applied to the download step of a build job on the build worker (answers to questions 2 and 12).*
- **FR-073a**: The Sync API and each sync worker MUST read the proxy and the certificates from their own
  environment, which the deployment sets, when they start, and MUST NOT need an image rebuild for a change of them:
    - the proxy: each of `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY`, `https_proxy`, `http_proxy` and `no_proxy` that
      the environment sets, copied with the same name and value into the environment of each `uv` and `git` process
      of FR-073. No other proxy variable is passed. The service MUST NOT check or change the values, and MUST treat
      each as a secret in a log, because a proxy address can hold a user name and a password;
    - the certificates: the bundle of the public certificate authorities and of the files of
      `INFRAHUB_SYNC_CA_CERTIFICATES`, read from `INFRAHUB_SYNC_CA_DIRECTORY` at start, given to `uv` as
      `SSL_CERT_FILE` and to `git` as `GIT_SSL_CAINFO`.

  A test MUST prove that a proxy and a certificate bundle reach both `uv` and `git`, with a local proxy that both
  programs use. *Added on 2026-12-02 (second session).* *Changed on 2026-12-07: the build worker read them (answer to
  question 2: the Sync API needs the proxy variables).*
- **FR-074**: *Removed on 2026-12-07: a build job whose worker disappears. There is no build job (decision 1 of
  2026-12-05).*
- **FR-075**: An install whose lock takes a library from a local path, a directory, Git or a URL MUST be refused when
  the Sync API reads the lock, before anything is stored, with `adapter-source-local-path`. The refusal MUST name
  the dependency. A member of the workspace is accepted under the rule of
  [`brief-adapters-workspace.md`](./brief-adapters-workspace.md), which is outside this specification. *Changed on
  2026-12-07: the build job of an adapter source failed when the worker read the lock, and a source archive was
  refused when it was sent (answers to questions 2 and 19).*

#### The package index of the workers and adapter sources

- **FR-068**: Each sync worker and the Sync API MUST read the same package index settings, which the deployment sets, so
  that both use one set of deployment values: the index address (`INFRAHUB_SYNC_RUNTIME_INDEX_URL`), the additional
  indexes, the optional netrc file and the proxy variables. The documented default MUST be a public index, or a mirror
  or a proxy that authenticates by network. When an index needs a user name and a password, the service MUST read them
  from a netrc secret mounted on `sync-worker` and on the Sync API, and the documentation MUST state that any installed
  adapter can read that file, as it can already read the worker token and the database address. *Changed on 2026-12-02
  (second session): it was a setting of the Sync API that an administrator changed through the CLI or the API, with
  encrypted user names and passwords; later in that session, the settings moved to the build worker only. Changed on
  2026-11-30 (second): it was a worker setting with a stored credential; the additional indexes are from the fifth
  session.* *Changed on 2026-12-07: the index settings were on the build worker only (answers to the question on the
  alpha branch, to question 12 and to the question on the package index settings of the Sync API). The names of the
  setting of the additional indexes and of the netrc setting are not known.*
- **FR-068c**: *Removed on 2026-12-07: the build worker, its work pool and the `build` role of the worker command
  (decision 1 of 2026-12-05).*
- **FR-068a**: *Removed on 2026-12-07: `INFRAHUB_SYNC_SOURCE_BUILDS` is removed. A site that allows no install gives
  no account the `manage-adapters` permission (answer to question 9).*
- **FR-068b**: *Removed on 2026-12-07: the `source_builds` field of `GET /api/me` and of `whoami` is removed (answer
  to question 9).*
- **FR-069**: The token of an adapter source MUST NOT leave the Sync API. The Sync API MUST use it only in the `git`
  processes that fetch from that adapter source during an install, and only for the address stored with the value.
  The worker route that released the token to a build job MUST be removed. *Changed on 2026-12-02 (second session): the
  user names and passwords of the indexes are no longer released; they are settings of the worker (FR-068). Changed on
  2026-11-30 (second): it was a stored credential that the install request named.* *Changed on 2026-12-07: the Sync API
  released the token to the worker of a build job (answer to question 2).*
- **FR-072**: An administrator MUST be able to create, list and delete an adapter source, and to change its token.
  An adapter source has a name, an HTTPS address and an optional access token. Listing it MUST show the name, the
  address and whether a token is set, never the token. *Changed on 2026-12-07: a deletion was refused while a build
  job of the adapter source ran. Whether a deletion is refused while an active version or the list of FR-032a names
  the adapter source is not known.*
- **FR-072a**: The token of an adapter source MUST be encrypted with the key that encrypts stored credentials, and
  MUST NOT appear in a response, CLI output, web page, log or record. The Sync API MUST NOT store a user name or a
  password of a package index. Stored credentials stay for the sources and destinations of a sync, unchanged.
  *Changed on 2026-12-02 (second session): the user names and passwords of the package index setting are removed
  with the setting.*

#### The Adapters page of the web interface

Decision of 2026-12-01, [adapters-page-decision.md](adapters-page-decision.md); the page is described in
[contracts/web-interface.md](contracts/web-interface.md). Both were written for the model of 2026-12-02.

- **FR-084**: The web interface MUST have an Adapters page that every signed-in account opens from the main
  navigation. It MUST list every adapter with its active version, the adapter source it comes from, the account that
  installed it or `start`, when, the number of configurations that name the adapter, and the facts of FR-016. A side
  column MUST filter the list by adapter source. *Changed on 2026-12-07: the side column offered the Sync image and
  the uploaded files.*
- **FR-085**: An administrator MUST be able, on the Adapters page and without leaving it:
    - to install an adapter version from an adapter source, at a tag or a full commit and in a directory;
    - to update an adapter from its row. The row fills in the adapter source, the directory and the tag up to its
      version, `<name>/v`, so the administrator types only the version.

  The page MUST show the answer of the install, with the configurations that are not valid with the new version.
  *Changed on 2026-12-02 (second session): in prebuilt-only mode, FR-090a leaves only the prebuilt file.* *Changed on
  2026-12-07: the upload of a `.zip`, the row of an adapter of the Sync image, and the follow-up of a build job are
  removed (answer to question 7, decisions 1 and 9 of 2026-12-05).*
- **FR-086**: *Removed on 2026-12-07: the page read a `.zip` (answer to question 7).*
- **FR-087**: An administrator MUST be able to add an adapter source on the page. The page MUST fill in the name
  from the address with the rule of [adapters-page-decision.md](adapters-page-decision.md), and the administrator
  MUST be able to change it before saving. After the save, the new adapter source MUST be selected with its install
  form open. The token MUST be a password input, cleared after each answer, and shown on no page. "Add the OpsMill
  repository" MUST save `https://github.com/opsmill/infrahub-sync-adapters` in one press when no adapter source has
  its address. `infrahub-sync adapters sources create` without `NAME` MUST compute the name with the same rule, read
  the names taken from `GET /api/adapter-sources`, and print the name it used; one table of examples MUST test both
  implementations. *Changed on 2026-12-02 (second session): in prebuilt-only mode the page does not offer to add an
  adapter source (FR-090a); the CLI and the API still add one.* *Changed on 2026-12-07: the OpsMill repository was
  `https://github.com/opsmill/infrahub-sync`, and prebuilt-only mode is removed (decision 5 of 2026-12-05).*
- **FR-088**: *Removed on 2026-12-07: the build job on the page. The install answers in its request (FR-062).*
- **FR-089**: *Removed on 2026-12-07: the choice of a reserved name on the page (decision 8 of 2026-12-05).*
- **FR-090**: An account that is not an administrator MUST view the list and a side column built from the adapter
  sources that the active versions name (the name and the address that `GET /api/adapters` returns), with no
  install, update or add control, and a note to ask an administrator. The page MUST NOT request
  `GET /api/adapter-sources` for that account.
- **FR-090a**: *Removed on 2026-12-07: prebuilt-only mode on the page (answer to question 9).*

#### The Sync package and the image

- **FR-076**: The Sync package MUST hold no adapter. `genericrestapi` MUST leave the Sync package and become an
  adapter that can be installed on its own. *Changed on 2026-12-07: `genericrestapi` was part of the Sync package as a
  provided library (answer to question 8).* *Status on 2026-12-08: `genericrestapi` left the Sync package, and its
  project is in `opsmill/infrahub-sync-adapters`. The Infrahub module stays in `infrahub_sync/adapters/` until T282.*
- **FR-077**: *Removed on 2026-12-07: the maintained adapters are not published to PyPI (decision 5 of 2026-12-05).*
- **FR-079**: The runtime image MUST hold the `git` and `uv` programs, each at a fixed version. Sync MUST NOT depend
  on a Git library in Python.
- **FR-081**: *Removed on 2026-12-07: the one build code of an adapter file (decisions 1 and 2 of 2026-12-05).*
- **FR-082**: *Removed on 2026-12-07: the image build, CI and the release workflow no longer build `ipfabricsync`
  (decisions 2 and 9 of 2026-12-05). How a sync worker reads the `urllib3-future` isolation index is not known.*

#### Development and tests

- **FR-070**: A bare `pytest` in the repository MUST run only the offline tests, through a marker expression in
  `addopts`. The smoke tests MUST skip when the container that publishes the API port belongs to another Compose
  project than the one that `invoke dev.smoke` names (decision 6).
- **FR-071**: `AGENTS.md` MUST label `adapters install` as needing human approval, and `adapters install --check`,
  `adapters list`, `adapters show` and `adapters history` as safe. It MUST label `adapters sources create`,
  `adapters sources set-token` and `adapters sources delete` as needing human approval, and `adapters sources list`
  as safe. *Changed on 2026-12-02 (second session): the labels of the removed `adapters package-index` commands go.*
  *Changed on 2026-12-07: `adapters activate` is removed (decision 7 of 2026-12-05).* *Changed on 2026-12-08 by the
  product owner: `adapters remove` stays, and `AGENTS.md` MUST label it as needing human approval.*
- **FR-083**: *Removed on 2026-12-07: the package index of the development stack served the maintained adapter
  packages, which are no longer published (decision 5 of 2026-12-05). What the development stack needs to install
  adapters from Git is not known.* *Answered on 2026-12-08: the development stack installs from
  `opsmill/infrahub-sync-adapters` on GitHub; see Open Questions (T285).*

#### Governance and documentation

- **FR-049**: Constitution principle III, which said that a new adapter MUST live in
  `infrahub_sync/adapters/<name>.py`, MUST be amended under the amendment rule of the constitution: a written
  proposal, a migration plan and a version increment. The amendment MUST be merged before, or with, the first
  change that moves an adapter out of the Sync package. *Done: record 0058, constitution 2.0.0. FR-100 amends
  principle III again.*
- **FR-049a**: Constitution principle VI MUST get a third exception, under the amendment rule, with the version
  2.1.0 to 2.2.0: the Sync API MAY store the access values of an adapter source and of the package index setting,
  and releases them only to the `worker` account, only for a build job in progress, and only to the address stored
  with the value; the build does not pass a value to code of the project, does not write it into the environment,
  an image, a log or a record, and discards it after the build. The amendment MUST be in this branch, with the
  first code that releases such a value, and MUST include the change of principle III of FR-049b.
  *Done: record 0064, constitution 2.2.0. FR-049c narrows the exception, and FR-100 replaces it.*
- **FR-049c**: The third exception of constitution principle VI MUST be narrowed, under the amendment rule, to
  the access token of an adapter source: the Sync API no longer stores the user names and passwords of package
  indexes, which become settings of the worker (FR-068). The amendment needs a written proposal, the review and
  approval of a maintainer, and a version increment; the proposed increment is 2.2.1 to 2.3.0 (task T198), which
  the maintainer confirms. It MUST be merged with the change that removes the package index setting. *Added on
  2026-12-02 (second session). FR-100 replaces it.*
- **FR-049b**: Constitution principle III MUST say that `genericrestapi` MAY be part of the Sync package, as a base
  that other adapters build on, next to the Infrahub adapter. The change is part of the amendment of FR-049a, one
  version 2.1.0 to 2.2.0 (third session of 2026-11-30). *Done: record 0064, constitution 2.2.0. Changed on
  2026-12-07: the principle III part of record 0064 is replaced (answer to question 8, FR-100).*
- **FR-050**: The developer documentation on adding and testing an adapter, and the page on local adapters, MUST
  describe the route of this specification and link to the author guide of FR-078.
- **FR-078**: A public guide for adapter authors outside OpsMill MUST exist in 3.0, separate from the developer
  guides. It MUST describe:
    - the layout of a project and its `uv.lock`, and the provided libraries;
    - the install from an adapter source at a tag or a full commit and in a directory, and `--check`;
    - that the most recent install is the active version, and that an earlier version is made active again by an
      install of its tag;
    - the pre-heat, and the install by a run when the pre-heat has not finished;
    - what the install refuses, including a lock that takes a library from a local path.

  *Changed on 2026-12-02 (second session): it named the package index setting.* *Changed on 2026-12-07: it described the
  source archive, the build states, `activate`, extending a maintained adapter from PyPI and the source build of
  `ipfabricsync`. How an author extends a maintained adapter, now that it is not on PyPI, is not known.*
- **FR-080**: The operator documentation MUST describe the network that a deployment needs and the settings of the
  Sync API and of the sync workers:
    - the Sync API reaches the Git addresses that administrators register, and `github.com` for the list of
      maintained adapters; it holds the encryption key and every stored credential;
    - the Sync API and each sync worker reach the package index, a mirror or a proxy;
    - the package index settings and the optional netrc secret of `sync-worker` and of the Sync API, with the
      statement of FR-068;
    - the known risk of FR-092: the Sync API imports the Infrahub adapter, so an administrator who installs another
      Infrahub adapter gives it the privileges of the Sync API;
    - the proxy variables and the certificates of FR-073a, on the Sync API and on every sync worker;
    - the volume of installed versions (FR-030a);
    - that the SBOM of the image does not cover adapters.

  It MUST give a Compose example and a Kubernetes example, including a ConfigMap labelled
  `config.openshift.io/inject-trusted-cabundle` for the certificates. Both examples MUST say that `NO_PROXY` names
  the hosts that the services and the runs reach without the proxy, and that a change of a setting takes effect
  when the service starts again, with no image rebuild. Limiting the network of the deployment is the job of the
  operator. *Changed on 2026-12-02 (second session): the build network moves to the deployment, to the build worker
  only, and the examples are added.* *Changed on 2026-12-07: it described the build worker, its settings and
  prebuilt-only mode (decisions 1 and 4 of 2026-12-05, answers to questions 2, 12, 13 and 20).*

#### New requirements of 2026-12-07

- **FR-091**: The Sync API MUST store the fetched source of each version in PostgreSQL, in one row written in the
  same transaction as the version row and the history entry. The row MUST hold the adapter directory, the root
  `pyproject.toml` and `uv.lock` of the workspace, and the workspace members that the adapter uses, and MUST hold no
  wheel. Sync MUST record its SHA-256. No adapter object MUST be written to S3. A size limit MUST refuse an install
  whose source is too large. The name and the default of the limit are not known. *Added on 2026-12-07 (answer to
  question 3).*
- **FR-092**: The Sync API MUST install and pre-heat the Infrahub adapter as a sync worker does (FR-030c, FR-094),
  with the package index settings of FR-068, for branch review. The Sync API imports that adapter inside the service
  that holds the encryption key and every stored credential. This is accepted as a known risk, for now, and the
  operator documentation MUST describe it (FR-080): only the Infrahub adapter of the official repository, at the
  commit that the list of FR-032a pins, is expected there, and an administrator who installs another Infrahub adapter
  gives it the privileges of the Sync API. The decision is reviewed again when the module is split. *Added on
  2026-12-07 (answers to the question on how much of the Infrahub module moves, to the question on the Infrahub
  adapter in the Sync API and to the question on the package index settings of the Sync API).*
- **FR-093**: Verify, apply and resume of a saved plan MUST load the Infrahub adapter version that the plan
  recorded, also when a newer version was installed after the plan. When that version cannot run under the current
  Sync, apply MUST be refused, and the message MUST say that a new plan is needed. *Added on 2026-12-07 (answer to
  the question on the Infrahub adapter version of verify, apply and resume).*
- **FR-094**: Each sync worker MUST install every active version before a run needs it (pre-heat):
    - the install transaction MUST send a PostgreSQL notification (`NOTIFY`), and each sync worker MUST keep one
      connection that listens (`LISTEN`) and pre-heat when a notification arrives;
    - at its start and after each reconnection, the worker MUST read all active versions, so a notification sent
      while it was disconnected is not lost;
    - with a SQLite product store, the worker MUST read the active versions at its start only;
    - a run whose version is not ready MUST install it itself;
    - the pre-heat MUST NOT stop the worker when it fails.

  Several Sync API replicas MUST work, and no new service is needed. *Added on 2026-12-07 (decision 11 of
  2026-12-05, answer to question 16).*
- **FR-095**: Each worker MUST record the versions that it has ready and its last pre-heat error. The health page and
  `adapters show` MUST give, for each version, the number of workers that have it ready. *Added on 2026-12-07
  (answer to question 13).*
- **FR-096**: The expiry task (`sync:expiry`) MUST remove the stored source of a version when the version is not
  active and no unfinished run uses it. A finished run MUST keep its record of the version, the commit and the
  SHA-256 of the lock. Version rows and history rows MUST be kept. *Added on 2026-12-07 (decision 12 of 2026-12-05,
  answer to the question on the removal of the stored source).*
- **FR-097**: A start that cannot reach Git or the package index, or whose install is refused, MUST continue.
  Bootstrap MUST log the failure and complete, so the Sync API starts and an administrator can correct the proxy, the
  token or the network. The adapter list and the health page MUST show the pending install or migration with its
  cause. The Sync API MUST try again at an interval, and an administrator MUST be able to start the install of the
  listed version. Until it succeeds, a run that needs the adapter MUST be refused with its cause. The interval is not
  known. *Added on 2026-12-07 (answer to question 11).*
- **FR-098**: A Sync release MUST follow four steps:
    1. the release branch fixes `infrahub_sync/provided_libraries.json`;
    2. a workflow of `opsmill/infrahub-sync-adapters` locks each adapter again against those versions, runs its
       tests, and tags each adapter whose lock changed;
    3. the release pull request updates the list of FR-032a with the new tags and commits, and CI checks that
       `version_causes` gives no cause for any listed adapter under the libraries of the release;
    4. Sync is published to PyPI and the image is built.

  A release whose list fails the check MUST NOT be published. The check of a run MUST compare version ranges, not
  exact versions, and MUST refuse a version only in the four cases of FR-015. *Added on 2026-12-07 (answer to
  question 21).*
- **FR-099**: The parts of the earlier model MUST be removed:
    - the service `sync-build-worker`, its work pool, the `build` role of the worker, the build jobs and the build
      process (decision 1 of 2026-12-05);
    - the adapter file, its storage in S3, `adapters install --file`, `--allow-reserved-name` and `adapters build`
      (decision 2 of 2026-12-05);
    - the activation, `adapters activate` and the kept files (decision 7 of 2026-12-05);
    - the package index settings of builds and the reserved names (decision 8 of 2026-12-05);
    - the adapters of the Sync image and its stage that builds them (decision 9 of 2026-12-05);
    - `adapters install DIRECTORY`, the upload routes and the `.zip` panel of the web interface (answer to question
      7);
    - `INFRAHUB_SYNC_SOURCE_BUILDS` and the `source_builds` field of `whoami` (answer to question 9);
    - the worker route that released the token of an adapter source to a build (answer to question 2).

  *Added on 2026-12-07.*
- **FR-100**: Constitution principle III MUST be amended so that the Sync package holds no adapter, the Infrahub adapter
  included, and the principle III part of record 0064 MUST be replaced. Constitution principle VI MUST be amended for
  the token of an adapter source, which only the Sync API uses (FR-069), and for the netrc secret of `sync-worker` and
  of the Sync API (FR-068). Both amendments follow the amendment rule of the constitution. *Added on 2026-12-07 (answers
  to questions 6 and 8; the principle VI part follows from the answers to questions 2 and 12 and from
  [`handoff-2026-12-05.md`](./handoff-2026-12-05.md), "Amendments of the constitution and records needed").*
- **FR-101**: During the install request, the Sync API MUST read the metadata of each locked wheel from the package
  index of FR-068: the PEP 658 metadata file, or the wheel itself when a mirror does not serve that file. It MUST check
  a metadata file against the hash that the index gives for it, and a downloaded wheel against the hash of the lock. It
  MUST store the requirements of each library with its version, and MUST keep no wheel. It MUST check that every locked
  file exists for both processor types of the image, and MUST refuse the install, with the library and the processor
  type, when one does not. The run check of FR-027 MUST read the stored requirements. An install MUST be refused when
  the package index cannot be reached. *Added on 2026-12-07 (answer to the question on the version ranges of locked
  libraries). Changed on 2026-12-07: the check of a metadata file against the hash that the index gives (answer to the
  question on how the metadata is trusted).*
- **FR-102**: When a worker installs a version, on a sync worker or in the Sync API, it MUST read the METADATA of
  the installed wheels, which match the hashes of the lock, and compare it with the requirements that the install
  stored (FR-101). A mismatch MUST refuse the version on that worker, and MUST be reported as a pre-heat error is
  reported (FR-095). *Added on 2026-12-07 (answer to the question on how the metadata of PEP 658 is trusted).*

### Key Entities

*Rewritten on 2026-12-07.*

- **Adapter**: a named connector to one system, the Infrahub adapter included. After this change it has installed
  versions, one of which is active.
- **Adapter version**: one version of an adapter, with the adapter name, the version, the checksum of the stored
  source, the SHA-256 of the lock, the declaration, the adapter source, the address, the tag or commit, the
  directory, the commit SHA, the actor that installed it and the time. A name and version keeps one checksum. Its
  row stays after its stored source is removed. *Changed on 2026-12-07.*
- **Stored source**: the fetched source of one adapter version in PostgreSQL: the adapter directory, the root
  `pyproject.toml` and `uv.lock` of the workspace, and the workspace members that the adapter uses, with its
  SHA-256. *New on 2026-12-07.*
- **Active version**: the version of each adapter that every plan and sync loads: the version installed most
  recently. *Changed on 2026-12-07.*
- **History entry**: one install by an account, by bootstrap or by the migration, with the actor, the version, the
  time, the reason, the source address, the tag, the commit and the checksum. It never changes. *Changed on
  2026-12-07.*
- **Adapter source**: a Git repository that an administrator records with a name, an HTTPS address and an
  optional access token. Bootstrap records `opsmill/infrahub-sync-adapters`.
- **List of maintained adapters**: a data file of the Sync Python package that gives, for each maintained adapter,
  the name, the repository address, the directory, the tag and the full commit SHA. It replaces
  `/opt/infrahub-sync/image_adapters.json`. *New on 2026-12-07.*
- **Installed directory**: one adapter version installed on one sync worker or in the Sync API, with its manifest.
  *New on 2026-12-07.*
- **Worker readiness**: the versions that one worker has ready and its last pre-heat error. *New on 2026-12-07.*
- **Package index settings of the sync workers and the Sync API**: `INFRAHUB_SYNC_RUNTIME_INDEX_URL`, the additional
  indexes, the optional netrc secret, the proxy and the certificates, read from the environment. Both services read
  the same values. They are not stored by Sync. *Changed on 2026-12-07: they
  were the build network settings of the build worker.*
- **Source builds setting**: *Removed on 2026-12-07 (answer to question 9).*
- **Build job**: *Removed on 2026-12-07 (decision 1 of 2026-12-05).*
- **Capability declaration**: what one adapter version accepts and supports. It was an entry of a fixed table in
  the Sync package. It becomes data in the directory of the adapter.
- **Configuration**: it exists today and is not changed. Its source names the adapter.
- **Configuration version**: it exists today and stays immutable. Sync records each adapter version it was
  validated with.
- **Schedule**: it exists today and is not changed. Its runs use the active version of the adapter.
- **Run**: it exists today. It gains the name, the version, the commit SHA and the SHA-256 of the lock of each
  adapter it loaded, the Infrahub adapter included.
- **Provided libraries**: the list of third-party libraries and versions of one Sync release. It is new as
  published information.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: An administrator makes a released fix of a maintained adapter available to every configuration
  that names the adapter with one install command, with no change of the Sync image and no restart of a service.
- **SC-002**: For each maintained source adapter that loaded before this change, a plan built from the same
  recorded source and destination data is identical before and after this change. The IP Fabric and Slurp'it
  adapters, which did not load before, load and build a plan from recorded data.
- **SC-003**: In a new deployment that reaches GitHub and a package index, the Infrahub adapter is installed with no
  administrator action, and a team runs its first plan with a maintained source adapter after one install. *Drafted
  on 2026-12-07, not confirmed by the product owner.*
- **SC-004**: 100% of plan and sync runs record the name, the version, the commit SHA and the SHA-256 of the lock
  of the source adapter and of the Infrahub adapter they used. *Drafted on 2026-12-07, not confirmed by the product
  owner.*
- **SC-005**: In 100% of cases, a stored source that does not match its SHA-256, or an installed directory that does
  not match its manifest, is not imported. *Drafted on 2026-12-07, not confirmed by the product owner.*
- **SC-006**: No conflict of a Sync version range or of a provided library version is first reported by a run. Each
  is reported by the install, by the start, or by the CI check of a Sync release. *Drafted on 2026-12-07, not
  confirmed by the product owner.*
- **SC-007**: The Sync package and the Sync image contain zero adapters and zero vendor clients, except
  `prometheus-client`. Prefect requires it, so Sync provides it and the Prometheus adapter does not carry it
  (product owner decision, 2026-11-26). *Drafted on 2026-12-07, not confirmed by the product owner.*
- **SC-008**: Loading an adapter version that the pre-heat installed adds less than 1 second to a run. The time
  that an install by a run adds is not known. *Drafted on 2026-12-07, not confirmed by the product owner.*
- **SC-009**: Releasing one maintained adapter changes the version of that adapter only.
- **SC-010**: An administrator installs an adapter from an adapter source at a tag with one command, and the next
  plan of a configuration that names the adapter loads the installed version. *Drafted on 2026-12-07, not confirmed
  by the product owner.*
- **SC-011**: *Removed on 2026-12-07: the activation of a kept version with outbound network closed (decisions 4 and
  7 of 2026-12-05).*
- **SC-012**: A test project whose build backend and whose modules write a marker file when they run leaves no
  marker file after its install and its pre-heat. *Drafted on 2026-12-07, not confirmed by the product owner.*
- **SC-013**: In 100% of installs and pre-heats from a private adapter source or through a package index with a
  password, the token, the password and the proxy address appear in no response, CLI output, log line or record.
  The token leaves the Sync API only to the address stored with it, and the password goes to no other host than the
  host of its index. *Drafted on 2026-12-07, not confirmed by the product owner.*
- **SC-014**: No run of a configuration version that is not valid with the active version reads its source.
- **SC-015**: `GET /api/health` without sign-in shows no adapter name, version or cause code.
- **SC-016**: *Removed on 2026-12-07: reserved names are removed (decision 8 of 2026-12-05).*
- **SC-017**: An administrator adds an adapter source and installs an adapter from it in one visit of the Adapters
  page, with no other page and no CLI command. *Drafted on 2026-12-07, not confirmed by the product owner.*
- **SC-018**: A Sync API and a sync worker that reach the network only through a proxy, and trust a mirror only
  through a certificate of an internal certificate authority, install and pre-heat an adapter from a private adapter
  source after a change of their deployment settings and a restart, with no image rebuild. *Drafted on 2026-12-07,
  not confirmed by the product owner.*
- **SC-019**: *Removed on 2026-12-07: prebuilt-only mode is removed (answer to question 9).*
- **SC-020**: After an install, each running sync worker starts its pre-heat of the new version on the notification,
  with no timer, and a worker that was disconnected has the version ready after it reconnects. *Drafted on
  2026-12-07, not confirmed by the product owner.*
- **SC-021**: 100% of Sync releases whose list names an adapter version for which `version_causes` gives a cause are
  refused by CI before they are published. *Drafted on 2026-12-07, not confirmed by the product owner.*
- **SC-022**: A start that cannot reach Git or the package index completes, and the Sync API answers. *Drafted on
  2026-12-07, not confirmed by the product owner.*
- **SC-023**: The migration replaces 0% of adapters whose active version came from another address or directory
  than the list names. *Drafted on 2026-12-07, not confirmed by the product owner.*

## Assumptions

*Rewritten on 2026-12-07.*

- "Refresh", in the words of the product owner, means installing a newer version. *Changed on 2026-12-07: the
  earlier version is no longer kept for an activation.*
- Stored credentials (`infrahub-sync credentials`) already serve any adapter name. The brief did not test this
  with a new adapter.
- No production deployment of 3.0 exists. The tables of adapter versions, history and runs are new on the branch of
  this specification, and can be redefined. A development stack of the earlier model needs empty volumes
  ([`handoff-2026-12-05.md`](./handoff-2026-12-05.md), "Migration"). What a deployment of an alpha release does is
  not known.
- The supported platforms are unchanged: the Python version and the processor types of the published Sync image.
  A worker installs the wheels of its own platform.
- An author who writes or changes an adapter tests it by installing it from a Git repository in a local
  development deployment, and by running `plan`.
- The CLI always needs the Sync API, except for `configs convert`.
- A deployment needs network access, "at least a proxy or a mirror of PyPI when downloading" (decision 4 of
  2026-12-05). Sync no longer supports a site with no network.
- `opsmill/infrahub-sync-adapters` becomes public after the tests (decision 13 of 2026-12-05). A deployment then
  needs no token to install a maintained adapter. While it is private, the adapter source that bootstrap records
  needs a token.
- An installed adapter runs in the process of a stage, which holds the database address, the S3 secret, the Prefect
  authentication string, the worker token and the released credentials of the source and of the destination
  ([`handoff-2026-12-05.md`](./handoff-2026-12-05.md), "Security of the whole"). The isolation is deferred to spec
  032.

## Dependencies

*Rewritten on 2026-12-07.*

- [SYNC-108](https://opsmill.atlassian.net/browse/SYNC-108): the IP Fabric and Slurp'it adapters could not load
  before this change. SC-002 treats them apart for this reason.
- [SYNC-208](https://opsmill.atlassian.net/browse/SYNC-208): only the NetBox adapter is run against a real
  service. SC-002 therefore compares plans from recorded data.
- [SYNC-193](https://opsmill.atlassian.net/browse/SYNC-193): FR-024 records and applies the refusal.
- The uv workspace of `opsmill/infrahub-sync-adapters`, `genericrestapi` and the Infrahub adapter as members, and the
  member rule of `infrahub_sync/adapter_files/lock.py`, from
  [`brief-adapters-workspace.md`](./brief-adapters-workspace.md). FR-005, FR-075 and FR-091 depend on them. Until the
  workspace exists, this specification can be tested against the repository with one lock for each project.
- The release process of this repository ([`RELEASING.md`](../../../RELEASING.md)) must follow the four steps of
  FR-098, and `opsmill/infrahub-sync-adapters` must have the workflow of its second step.
- The amendments of constitution principles III and VI (FR-100), and the records that replace 0058, 0062, 0063 and
  0065 in part or in whole ([`handoff-2026-12-05.md`](./handoff-2026-12-05.md), "Amendments of the constitution and
  records needed").
- The branch `feat/git-only-adapter-alpha` (commit `43e1c591e`). The implementation reuses three of its parts: the
  install of locked wheels on a sync worker (`infrahub_sync/adapter_files/git_runtime.py`), the directory cache with
  leases, and `INFRAHUB_SYNC_RUNTIME_INDEX_URL`.

## Out of Scope

- A destination adapter other than Infrahub. The Peering Manager destination is a 3.0 item of its own.
- Declaration fields for source system versions, targeted fetch, presence listing, recovery levels, write modes,
  review support, telemetry and redaction. INFP-654 lists them; they arrive with the checks that use them.
- File signatures, from OpsMill, a partner or a team (decision F).
- A check of the adapter versions against the next Sync release before an upgrade (decision K).
- A Git reference over SSH (decision J).
- A limit of the network of the deployment enforced by Sync: it is the job of the operator (FR-080).
- The conformance suite. It is specification 3, after 3.0.
- An adapter installed next to Sync in a deployment, through a package installer, an image or a volume.
- The entry point group and the Python declaration function of pull request #445.
- An adapter that runs in its own process, separate from the engine.
- A virtual environment for each run, with the Sync engine as a subprocess (held on 2026-11-28; see
  `handoff.md`, "Decisions taken since 2026-11-26").
- The uv workspace of `opsmill/infrahub-sync-adapters`, `genericrestapi` as a member, and the member rule of the lock
  check (moved on 2026-12-07 to [`brief-adapters-workspace.md`](./brief-adapters-workspace.md)).
- An SBOM for each adapter tag. A later change builds one from the adapter's `uv.lock` (answer to question 20).
- A site with no network, and the install of a prebuilt adapter file (decisions 2 and 4 of 2026-12-05).
- Publishing the maintained adapters to PyPI (decision 5 of 2026-12-05).

## Open Questions

*Rewritten on 2026-12-07.* The sessions of 2026-12-05 and 2026-12-07 do not decide these points:

- When `opsmill/infrahub-sync-adapters` becomes public. While it is private, bootstrap and the tests of the new model
  need a stored token for the adapter source.
- How long a first install of `msgraphsync` takes through a proxy, and so the time that an install by a run adds
  (SC-008).
- What a deployment of an alpha release does at its first start with this release. Its active versions came from the
  Sync image or from `https://github.com/opsmill/infrahub-sync`, so the migration of FR-032 does not replace them,
  and its runs of the Infrahub adapter need an install.
    - 3.0.0a6 was published as a pre-release on 2026-11-26 (tag `3.0.0a6`). On 2026-12-07 the commit "Prepare
      Infrahub Sync 3.0.0a7 (#464)" is on `feature/v3-develop`, but `git tag -l '*3.0.0a*'` and the tags of `origin`
      list no tag `3.0.0a7`, so whether 3.0.0a7 is published is not known.
    - Whether a deployment of those alphas holds image adapters that the migration must handle is not known.
    - *Checked on 2026-12-07 during the unattended run:* 3.0.0a7 is published on PyPI and as the image
      `registry.opsmill.io/opsmill/infrahub-sync:3.0.0a7`, built from `a14806269` (pull request #464, merged), with
      no Git tag. Neither `3.0.0a6` nor `a14806269` has an `adapter_versions` table in `infrahub_sync/product_store/`,
      so a deployment of either alpha holds no adapter version, and an upgrade starts as a new deployment (T268).
- Whether bootstrap of a new deployment installs only the Infrahub adapter, as the answer to question 6 says, or also
  the other adapters of the list.
- Whether Sync tells the administrator that the list names a newer version than an active version that can still
  run (FR-034).
- *Answered on 2026-12-08 by the product owner:* whether an administrator can still remove an adapter version by
  hand (`adapters remove`, FR-042 to FR-044). The command stays; see the session of 2026-12-08.
- Whether `adapters install --check` stays, and whether it fetches the whole source and runs every check of FR-015
  (FR-055).
- *Answered on 2026-12-07:* whether the install checks that the lock holds a wheel and a hash for each platform of
  the image. The Sync API reads the metadata of each locked wheel during the install and checks that every locked
  file exists for both processor types (FR-101).
- Whether the check for content that would run or be imported without the adapter asking for it applies to an
  installed directory (FR-015).
- Whether a deployment names the `urllib3-future` isolation index of `ipfabricsync` as an additional index of the
  package index settings, and whether the documentation gives it. The sessions say that the settings include
  additional indexes, but not their setting name; the alpha branch has `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS`
  (FR-066, FR-068, FR-082).
  *Answered on 2026-12-08:* the additional indexes are `INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS`, read by the Sync API
  and the sync workers, and `docs/docs/adapters/ipfabric.mdx` names the isolation index. The install matches a wheel
  link whose file name is percent-encoded (session of 2026-12-08).
- The name of the netrc setting (FR-068). *Changed on 2026-12-07: which index settings the Sync API reads is answered
  in the session of 2026-12-07: the same as the sync workers.*
- The name and the default of the size limit of a stored source (FR-091). The alpha branch has
  `INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES`.
- Whether the setting of the directory of installed versions keeps the name `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`,
  whether a limit on the size of that volume stays, and what a run does after it finds a directory that does not
  match its manifest (FR-030a, FR-030c).
- How Sync recognises the Infrahub adapter, whose declaration states the role `destination` (FR-011).
- Whether a deletion of an adapter source is refused while an active version or the list of maintained adapters names
  it (FR-072).
- The interval at which the Sync API tries a pending install again (FR-097).
- What the development stack needs to install adapters from Git, now that its package index served adapter packages
  (FR-083), and what `infrahub-sync demo prepare netbox` and `invoke dev.demo` install.
  *Answered on 2026-12-08 (T285, decided by the advisor during the unattended run, not confirmed by the product
  owner):* a Git server of the development stack serves this repository's own `adapters/` tree; nothing is copied
  from the private repository. `invoke dev.demo` installs `adapters/netbox` from it through the adapter source
  `development-stack`; `infrahub-sync demo prepare netbox` installs nothing and needs an installed `netbox` version.
  *Changed on 2026-12-08 by the removal of the adapters from this repository:* the development stack has no Git
  server. `invoke dev.demo` creates the adapter source `opsmill` for
  `https://github.com/opsmill/infrahub-sync-adapters.git` when it is missing, and installs `adapters/netbox` at a
  pinned commit, which needs network access. While that repository is private, it passes the token of
  `INFRAHUB_SYNC_DEV_ADAPTER_SOURCE_TOKEN` when the shell sets it.
- How an author outside OpsMill extends a maintained adapter, now that it is not on PyPI (FR-078).
  *Answered on 2026-12-08 (T286, decided by the advisor during the unattended run, not confirmed by the product
  owner):* the documentation states what the product does: an adapter source is any registered HTTPS repository, a
  fork included.
- The answer to question 3 stores the source in PostgreSQL, and the answer to question 16 describes a SQLite product
  store. Where a deployment with a SQLite product store keeps the stored source is not stated.
