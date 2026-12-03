# Feature Specification: Maintained adapters are registered, not built into Sync

**Feature Branch**: `031-registered-adapters`

**Created**: 2026-11-24

**Revised**: 2026-11-30, for the adapter model that the product owner decided on 2026-11-29 and 2026-11-30
(section "Clarifications", session 2026-11-30); 2026-12-02, for source builds as deployment configuration
(section "Clarifications", second session of 2026-12-02)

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

The partner that maintains [forward-infrahub](https://github.com/forwardnetworks/forward-infrahub) asked in issue
#444 for a way to declare the capabilities of an adapter that is installed next to Sync, and proposed one in pull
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

- **Maintained adapter**: a source adapter that OpsMill releases. There are ten: `aci`, `genericrestapi`,
  `ipfabricsync`, `msgraphsync`, `nautobot`, `netbox`, `peeringmanager`, `prometheus`, `slurpitsync`, `webex`.
  Since 2026-11-30 `genericrestapi` is part of the Sync package, beside the Infrahub adapter, and the other nine
  are adapter files.
- **Adapter project**: the source of one adapter: a `pyproject.toml`, a `uv.lock`, the declaration
  `infrahub-sync-adapter.json` and the package of the adapter. The maintained adapter projects are under
  `adapters/<name>/` in this repository.
- **Adapter file**: the one file that holds one version of one adapter: the adapter code, the capability
  declaration, and the third-party libraries that Sync does not provide. One build code makes it (FR-081): a
  worker builds it from a source, the image build and CI build the maintained adapters with it, and
  `infrahub-sync adapters build` runs it on a computer with network to make a prebuilt file for a site with none.
- **Adapter version**: one adapter file that Sync knows, by the adapter name and its version.
- **Active version**: the one adapter version of an adapter that every run of every configuration that names
  the adapter loads.
- **Kept version**: an adapter version whose file is still in the object store, so that an activation can make
  it active again without a build.
- **Install**: the administrator's action that adds an adapter version from a source archive, an adapter source
  or a prebuilt adapter file, and makes it the active version.
- **Activate**: the administrator's action that makes a kept version the active version, whether it is earlier or
  newer than the active one. It replaces the rollback of the first session of 2026-11-30.
- **Adapter source**: a Git repository that an administrator records once, with a name, an HTTPS address and an
  optional access token. A build request names an adapter source and a tag or commit, never a token.
- **History**: the list of the installs and activations of an adapter, kept after a file is removed.
- **Build job**: the work that a worker does to build an adapter file from a source archive or an adapter source.
  It has the states `waiting`, `building`, `built` and `failed`. Since the second session of 2026-12-02, only the
  build worker does it.
- **Build worker**: a worker service of its own, which polls the build work pool and runs only build jobs. Only it
  has the netrc file and the index settings of a build; the workers that run syncs never have them (FR-068c).
- **Capability declaration**: the data, inside the adapter file, that states what the adapter accepts and
  supports. Sync reads it without running adapter code.
- **Provided libraries**: the third-party libraries and versions that every run already has, because Sync itself
  uses them.
- **Build network settings**: the settings of the build worker, set by the deployment and read when it starts,
  that name the main package index and the additional indexes of a build, the file of their user names and
  passwords, the proxy and the certificates (FR-068, FR-073a). A project never names an index. *Changed on
  2026-12-02 (second session): it was the package index setting of the Sync API, which an administrator changed
  through the CLI or the API.*
- **Prebuilt-only mode**: a deployment whose Sync API sets `INFRAHUB_SYNC_SOURCE_BUILDS=false`. It installs only
  prebuilt adapter files (FR-068a).
- **Reserved name**: the name of an adapter that the Sync image carries. An install under that name is accepted
  only from an adapter source whose address is the OpsMill repository, at a release tag of that repository.
- **OpsMill repository**: `https://github.com/opsmill/infrahub-sync`.

## Clarifications

### Session 2026-11-24 (grilling of the idea brief, decided by the product owner)

- The maintained adapters stay in this repository, each as its own distribution with its own version. They do not
  move to separate repositories.
- The Infrahub adapter stays in the Sync package. It declares its capabilities through the same route as the
  others.
- An adapter is registered and updated through the Sync API. A custom image and a mounted volume were both
  rejected: an adapter release must not need a Sync release, and a Sync release must not need an adapter release.
- The vendor clients leave the dependencies of the Sync package and become part of the adapter file.
- Isolation is one process for each run. A stronger isolation, with the adapter in its own process and its own
  complete set of libraries, was rejected for this specification.
- A new deployment has the maintained adapters registered already. An administrator can remove them or register a
  newer version.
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
- The CLI always needs the Sync API. There is one way to deliver an adapter, the adapter file. Sync does not
  support an adapter installed next to it in a deployment.
- `webex` and `msgraphsync` stay maintained adapters.
- `ipfabricsync` and `slurpitsync` keep their names.
- A registered package can no longer select another adapter class through `source.adapter`. The product owner,
  who decides in place of the person named in SYNC-193, chose the refusal.
- The Peering Manager destination is a 3.0 item of its own. In this specification every registered adapter is a
  source.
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

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Use a fixed version of a maintained adapter without a Sync release (Priority: P1)

An administrator learns that OpsMill released a fix for the NetBox adapter. The administrator installs the new
version with one command, reads which configurations are not valid with it, and the next runs of every
configuration that names `netbox` use the fixed adapter. The Sync image stays the same and no service restarts.

**Why this priority**: it is the reason for the change. Before it the same fix needed a new Sync image.

**Independent Test**: in a deployment with NetBox adapter 1.4 active, install 1.5 from an adapter source at its
release tag, start a plan, and view the adapter version on the run. The image digest is the same before and after.

**Acceptance Scenarios**:

1. **Given** NetBox adapter 1.4 is active and 40 configurations name `netbox`, **When** the administrator installs
   1.5, **Then** 1.5 is the active version, 1.4 is a kept version, and the history records the install with the
   version, the checksum, the account, the time, the reason and the source.
2. **Given** the same deployment, **When** the administrator installs 1.5, **Then** Sync validates the latest
   configuration version of each of the 40 configurations and each configuration version that a schedule that is
   not deleted names, and the answer warns with each configuration that is not valid with 1.5, with its findings.
3. **Given** 1.5 is active, **When** a run of a configuration version that is valid with 1.5 starts, **Then** the
   run records the adapter name `netbox`, the version 1.5 and the checksum of that file.
4. **Given** a configuration version that is not valid with 1.5, **When** its next run starts, **Then** the run is
   refused with `adapter-version-not-validated` before any read, writes nothing, and does not count toward
   stopping its schedule. **When** the administrator registers a configuration version that is valid with 1.5,
   and changes the schedule to name it where a schedule names the earlier one, **Then** its next run is built with
   1.5.
5. **Given** 1.5 is active and 1.4 is kept, **When** the administrator activates 1.4, **Then** 1.4 is active again
   for every configuration with no build and no network access, the answer warns as an install does, and the
   history records the activation with the account.
6. **Given** 1.4 is active, **When** the administrator installs 1.5 with `--check`, **Then** Sync reports the same
   list of configurations that are not valid, and nothing is stored or changed.
7. **Given** an account that is not an administrator, **When** it tries to install, activate or remove an adapter
   version, or to manage an adapter source, **Then** Sync refuses, and the account
   can still list the adapters, view an adapter version with its declaration, and view the history.

`netbox` is a reserved name, so the install of 1.5 comes from an adapter source whose address is the OpsMill
repository, at the release tag of NetBox adapter 1.5 (FR-020, FR-047).

---

### User Story 2 - First plan in a new deployment with no adapter action (Priority: P1)

A team installs Sync in a network without internet access. The administrator registers a configuration that names
`netbox` and runs `plan`. The plan is built with the maintained NetBox adapter. The administrator installed no
adapter.

**Why this priority**: without it, the separation is a regression. Before it every adapter was present in every
deployment.

**Independent Test**: start a new deployment with outbound network access closed, list the adapters, register a
configuration for a maintained adapter and run a plan.

**Acceptance Scenarios**:

1. **Given** a new deployment without internet access, **When** the administrator lists the adapters, **Then**
   each of the nine maintained adapter files is listed with its active version and the origin "from the Sync
   image".
2. **Given** that deployment, **When** the administrator registers a configuration that names `netbox` and runs
   `plan`, **Then** the plan is built, and the run records the adapter version.
3. **Given** a plan built from recorded source and destination data before this change, **When** the same data is
   planned after this change with the same adapter, **Then** the two plans are identical.
4. **Given** a deployment of an alpha release with registered configurations, **When** it starts with this Sync
   release, **Then** the start installs and activates the version of each maintained adapter that the image
   carries, validates the configurations as an install does, logs the configurations that are not valid, and
   records each activation in the history as an action of the start. A plan of a valid configuration is built.
5. **Given** NetBox adapter 1.6 is active and the deployment is upgraded to an image that carries 1.7, **When** the
   deployment starts and 1.6 can run under the new Sync release, **Then** 1.6 stays active, 1.7 is added as a kept
   version that is not active, and the adapter list and the health check say that a newer maintained version is
   available. **When** the administrator activates 1.7, **Then** it becomes active.

---

### User Story 3 - Install an adapter from its source (Priority: P1)

An administrator, or an author outside OpsMill, has the source of an adapter project: a directory with
`pyproject.toml`, `uv.lock`, the declaration and the package of the adapter, or a tag of a Git repository that an
adapter source records. The administrator installs it with one command. A worker builds the adapter file without
running any code of the project, and the next plan loads it.

**Why this priority**: it is how a fix or a new adapter reaches a deployment without a person building files by
hand (decision C). The product owner made it part of this specification (decision G).

**Independent Test**: install the test adapter project from a directory, then from an adapter source at a tag, and
start a plan after each. Install a test project whose build backend and whose modules write a marker file, and
check that no marker exists after the build.

**Acceptance Scenarios**:

1. **Given** an adapter project directory with a `uv.lock`, **When** the administrator runs
   `infrahub-sync adapters install ./dir`, **Then** the CLI packs the project, the Sync API stores the source and
   creates a build job, a worker builds the adapter file, the version becomes active, and the command prints the
   state of the build job and the result of the install.
2. **Given** a project without `uv.lock`, **When** the administrator installs it, **Then** it is refused and
   nothing is stored.
3. **Given** a project whose lock takes a library from a local path, **When** the administrator sends the install,
   **Then** it is refused, and the message names the dependency and says to publish it to the package index.
4. **Given** a project whose `uv.lock` names a library that the package index holds only as a source distribution,
   **When** the build job runs, **Then** it ends `failed`, names the library, and installs nothing.
5. **Given** a test project whose build backend and modules write a marker file when they run, **When** a worker
   builds it, **Then** no marker file exists anywhere after the build.
6. **Given** an adapter source for a public repository, **When** the administrator installs from it at a tag and
   in a directory, **Then** the history records the adapter source, its address, the tag, the directory and the
   commit SHA that the tag named.
7. **Given** an adapter source for a private repository with an access token, **When** the administrator installs
   from it, **Then** the worker reads the repository with that token, the token is sent to no other address, and
   no answer, CLI output, log line or record holds it.
8. **Given** the Sync API sets `INFRAHUB_SYNC_SOURCE_BUILDS=false`, **When** the administrator installs from a
   directory or an adapter source, with or without `--check`, **Then** the CLI refuses it before it uploads
   anything, with a message that names the prebuilt adapter file, and the Sync API refuses the same request sent
   to its route. *Changed on 2026-12-02 (second session): it was the value `none` of the package index setting.*
9. **Given** a prebuilt adapter file, **When** the administrator installs it, **Then** it goes through the same
   checks, validation, history and activation as a built file, and no build job runs.
10. **Given** a source, **When** the administrator installs it with `--check`, **Then** Sync reads the declaration,
    validates the configurations, runs no build, says that the libraries were not checked, and stores nothing.
11. **Given** a project whose adapter extends the published package `infrahub-sync-netbox` under the name
    `netbox-acme`, **When** the administrator installs it, **Then** the build takes `infrahub-sync-netbox` from the
    package index as any other library, and `netbox-acme` becomes active.
12. **Given** a build worker that reaches the network only through a proxy, whose deployment sets `HTTPS_PROXY`, a
    certificate of an internal certificate authority in `INFRAHUB_SYNC_CA_CERTIFICATES`, a mirror in
    `INFRAHUB_SYNC_BUILD_INDEX_URL` and its password in the netrc file, **When** the administrator installs from a
    private adapter source, **Then** `git` and `uv` reach the repository and the mirror through the proxy and trust
    that certificate, the image is not rebuilt, and no answer, CLI output, log line or record holds the token, the
    password or the proxy address. *Added on 2026-12-02 (second session).*
13. **Given** a deployment with a build worker and a worker that runs syncs, **When** a configuration runs a plan
    and the administrator installs from an adapter source, **Then** the plan runs on the sync worker, the build job
    runs on the build worker, and the environment of the plan's process holds no index setting and no path of the
    netrc file. *Added on 2026-12-02 (second session).*

---

### User Story 4 - Remove a kept version that is no longer needed (Priority: P2)

An administrator removes a kept version, for example one with a known defect. Sync refuses to remove the active
version. Sync also removes the files of older versions by itself.

**Why this priority**: the first three journeys work without it. It lets a team stop keeping a version with a
known defect.

**Independent Test**: try to remove the active version, remove a kept version, install seven versions in a row and
list the adapter versions and the history.

**Acceptance Scenarios**:

1. **Given** NetBox adapter 1.5 is active, **When** the administrator removes 1.5, **Then** Sync refuses and says
   that the active version cannot be removed.
2. **Given** 1.4 is kept and not active, **When** the administrator removes it with a reason, **Then** its file
   is removed from the object store, 1.4 can no longer be activated, and the history entries that name 1.4 stay.
3. **Given** an adapter whose five most recently installed or added versions are kept and whose active version is
   older than all five, **When** the administrator installs another version, **Then** Sync removes the file of the
   oldest of the five, keeps the active version, and keeps the history entries.
4. **Given** the administrator removed a version that a start had added, **When** the deployment restarts or is
   upgraded, **Then** that version is not added again.
5. **Given** a removed version, **When** a person views an earlier run that used it, **Then** the run still shows
   the name, version and checksum it used.

---

### User Story 5 - A file that Sync must not run is refused before it is installed (Priority: P2)

An administrator installs a file or a source that is altered, that needs a library version that Sync does not
provide, that was built for another platform, or that uses a reserved name. Sync refuses it before it becomes
active and names the cause. No run meets the problem first.

**Why this priority**: installing an adapter selects code that runs on the worker with the credentials of the
source and of the destination. The journeys above must not open a way around the existing protections.

**Independent Test**: install one file for each refusal cause in a deployment with the default settings, and read
the refusal.

**Acceptance Scenarios**:

1. **Given** a file that needs a version of a provided library that this Sync release does not provide, **When**
   the administrator installs it, **Then** Sync refuses it and names the library and both versions.
2. **Given** a file built for another Python version or processor type than the Sync image, **When** the
   administrator installs it, **Then** Sync refuses it and names both.
3. **Given** a prebuilt file without the option `allow_reserved_name`, a source archive, an adapter source that is
   not the OpsMill repository, or the OpsMill repository at a commit identifier that is not a release tag, whose
   declaration names an adapter that the Sync image carries, **When** the administrator installs it, **Then** Sync
   refuses it and names the reserved name. With the option, a prebuilt file is installed, and its history entry
   and its event record "prebuilt file under a reserved name" (decision of 2026-12-01).
4. **Given** an active version whose stored file no longer matches its recorded checksum, **When** a run starts,
   **Then** the run is refused before anything is read from the source, and the reason names the adapter version.
5. **Given** an active version that does not support the Sync version of the deployment, **When** a run starts,
   **Then** the run is refused before anything is read from the source.
6. **Given** a package that sets `source.adapter`, **When** the administrator registers it, **Then** Sync refuses
   it and names the setting.
7. **Given** a configuration version registered before this release that sets `source.adapter`, **When** its run
   starts or an install validates it, **Then** Sync refuses the run or lists the configuration as not valid,
   names the setting, and says that a new configuration version without it is needed.
8. **Given** a file placed in the image or in a mounted directory that the list that the image build wrote does
   not name, **When** the deployment starts, **Then** Sync does not add it.
9. **Given** an active version and a Sync upgrade that changes a provided library it requires, **When** the
   deployment starts, **Then** the start installs and activates the version that the image carries (FR-032), and
   reports it.

---

### User Story 6 - OpsMill releases one adapter on its own (Priority: P3)

An OpsMill maintainer fixes the NetBox adapter and releases NetBox adapter 1.5. No Sync version changes, and no
other adapter is released.

**Why this priority**: it is the other half of the first journey, on the OpsMill side. The first journeys can be
shown with files and sources made by hand.

**Independent Test**: release one adapter from the repository and check that the Sync version is unchanged, that
a release tag, a PyPI package and a GitHub release with the prebuilt file exist for it, and that a deployment of the
current Sync release can install it from an adapter source at that tag.

**Acceptance Scenarios**:

1. **Given** a change to one maintained adapter, **When** the maintainer releases that adapter, **Then** a Git tag
   of this repository and the PyPI package `infrahub-sync-netbox` exist for the new version, and the Sync version
   and the other adapter versions are unchanged.
2. **Given** a Sync release, **When** it is published, **Then** each maintained adapter that its image carries is
   published to PyPI as `infrahub-sync-<name>` in the same release.
3. **Given** an adapter directory, **When** the maintainer runs the build command with no Sync API available,
   **Then** it produces the adapter file with the build code of the worker, and no code of the project runs.
4. **Given** an adapter release, **When** it is published, **Then** a GitHub release exists at its release tag with
   the prebuilt adapter file attached, for sites with no network.
5. **Given** a Sync release, **When** it is published, **Then** the list of provided libraries and versions for
   that release is published with it, and its release notes name the maintained adapter versions of its image
   and the earlier versions that it no longer runs (decision K).

### Edge Cases

- Two runs at the same time use two adapters that carry different versions of the same library. Each run has its
  own process, so each uses its own.
- A Sync upgrade changes the version of a provided library, and the active version no longer runs under it. The
  start installs and activates the version that the image carries, when the image carries one (FR-032). For an
  adapter that the image does not carry, the start reports the active version (FR-034), and its runs are refused.
- `peeringmanager` and `webex` are built on the generic REST API adapter, which is part of the Sync package since
  2026-11-30 (FR-005, FR-076). Their files no longer carry it.
- The IP Fabric vendor client needs 15 libraries that Sync does not provide. Some contain compiled code, and one
  (`urllib3-future`) is expected to replace a library that Sync provides. That library comes from another package
  index than the public one. The image build and CI name that index as an additional index; a deployment runs the
  version of the image with no change, and needs the index in `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` of its
  workers only to build `ipfabricsync` from source (FR-082).
- The Microsoft Graph adapter needs the Azure and Microsoft Graph clients, which no extra of the Sync package
  lists.
- An adapter file is larger than the limit that the deployment sets. The install refuses it and names the limit.
- The same adapter name and version is installed twice. With the same checksum, no file changes (FR-014). With
  another checksum, Sync refuses it with `adapter-version-exists`: a version never changes.
- An install of a version is interrupted after the file is stored and before the version is active. The active
  version stays as it was, and the history records no install.
- A run is in progress while an install or an activation changes the active version. The run already loaded its
  copy and ends as it would have.
- A run waits to start while an install or an activation changes the active version. It uses the version that is
  active when the run starts, and records it.
- A person starts a run of an earlier configuration version after an install, or changes a schedule to name one.
  That version has no recorded validation with the active version, so the run or the schedule change validates it
  first (FR-026a, FR-026b).
- A run is refused for its adapter several times in a row on a schedule. Such a refusal does not count toward the
  stop of the schedule (spec 021, FR-032), and the schedule shows that its runs are refused for their adapter; it
  says that it waits for an install or an activation only when one of these repairs the cause (FR-026c). A
  schedule that was stopped for another reason stays stopped after an install or an activation (FR-041a).
- A configuration source names `infrahub` or `genericrestapi`. Both adapters are part of Sync, so no adapter
  version is recorded or loaded, and the run records none.
- An adapter file carries compiled code, and the directory that the worker unpacks into is on a mount with the
  option `noexec`. The worker refuses the run with `adapter-unpack-dir-noexec` before it unpacks the file, and
  the message names `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` (FR-030a).
- The worker cannot write the unpack directory, for example because it is full. The run is refused with
  `adapter-unpack-dir-error`, which names a condition of the deployment (FR-030d).
- A development image is built again from changed source. Each build gives its files their own version, so a
  version never has two contents.
- A worker starts a run and cannot reach the object store. The run is refused before any read, as it is today
  when the store is unreachable.
- `configs convert` runs on the user's computer. It reads the declaration from the Sync API or from an adapter
  file.
- A configuration names an adapter that has no active version. Registration of the configuration is refused with
  `missing-adapter`.
- A build job starts while the package index cannot be reached. The build job ends `failed`, and the active
  version does not change.
- No build worker runs, or none polls the build pool. A build job, or the job of a check, stays `waiting` and ends
  `failed` with `adapter-build-not-taken` after three time limits of a build, as before the build worker existed;
  the active version does not change (FR-068c).
- A worker started with `--role sync` has `INFRAHUB_SYNC_BUILD_NETRC_FILE` or an index setting in its
  environment. It refuses to start and names the variable (FR-068c).
- The Sync API restarts with `INFRAHUB_SYNC_SOURCE_BUILDS=false` while a build job, or the job of a check, is
  `waiting` or `building`. When its worker asks for the access values of the job, the Sync API refuses, and the job
  ends `failed` with `adapter-source-builds-disabled` before any download (FR-068a).
- A worker sets `HTTPS_PROXY`, and `NO_PROXY` does not name a host that the worker or a run must reach directly.
  Python clients that read the proxy variables then send those requests through the proxy too: the requests of the
  worker to the Sync API, the object store and the orchestrator, and, because a run inherits the worker's
  environment, the requests of an adapter to the sources and destinations of a sync. Which clients of Sync and of
  the adapters read the variables is not known; the client of the credential route of a run reads none
  (`trust_env=False`). The operator documentation says that `NO_PROXY` names those hosts (FR-080).
- A build job runs longer than its time limit. Every process that the build started is ended, the build job ends
  `failed`, and nothing is installed.
- A worker disappears while a build job is `building`. The build job ends `failed` with its own cause code, and no
  other worker takes it; the administrator sends the install again (FR-074).
- An administrator removes the file of a kept version at the moment an activation of it starts. The activation is
  refused, or the removal is refused; never both succeed (FR-042).
- An administrator deletes an adapter source while a build job of it is `waiting` or `building`. The deletion is
  refused until the job ends (FR-072).

## Requirements *(mandatory)*

### Functional Requirements

#### What an adapter is after this change

- **FR-001**: Each maintained source adapter other than `genericrestapi` MUST be its own distribution with its own
  version, in this repository. Its version MUST be independent of the Sync version and of the other adapters.
  *Changed on 2026-11-30 (second): `genericrestapi` is part of the Sync package (FR-076).*
- **FR-002**: The Infrahub adapter MUST stay in the Sync package. It MUST declare its capabilities in the same
  format as the maintained adapters.
- **FR-003**: The names in a configuration MUST stay as they are today, including `ipfabricsync` and
  `slurpitsync`.
- **FR-004**: The Sync package and the Sync image MUST NOT depend on any vendor client. An adapter file MUST
  contain every third-party library that the adapter needs and that is not a provided library.
- **FR-005**: The modules that several adapters share, and the generic REST API adapter, MUST stay available to
  every adapter as part of what Sync provides. An adapter that is built on another adapter that Sync does not
  provide MUST take it as a library from the package index (FR-075).
- **FR-006**: Sync MUST publish, for each Sync release, the list of provided libraries and their versions.

#### The capability declaration

- **FR-007**: An adapter file MUST contain one capability declaration as data. It MUST state: the adapter name,
  the roles, the settings a configuration may use, the settings that hold a credential and how each maps to a
  stored credential, whether the adapter supports incremental reads, the adapter version, the Sync versions the
  adapter supports, and the format version of the declaration. It MUST also state every other fact about the
  adapter that the Sync package held in a table, so that the Sync package names no maintained source adapter
  that is an adapter file.
- **FR-008**: Sync MUST read a declaration without importing or running any code from the adapter file or the
  adapter project.
- **FR-009**: The check that mapping endpoints are relative, which `genericrestapi` and `peeringmanager` applied
  through a Python function, MUST become a rule that the declaration states as data and that Sync applies.
  A declaration MUST NOT carry code.
- **FR-010**: Every maintained adapter MUST have a declaration, a documentation page and an example,
  including `webex` and `msgraphsync`. Their declarations are new facts, so FR-012 does not apply to them.
- **FR-011**: A declaration of an adapter file MUST state the role `source` only. Sync MUST refuse a file whose
  declaration states the role `destination`.
- **FR-012**: Validation of a configuration MUST give the same findings for a maintained adapter as it gave
  from the fixed table, for the same package.

#### Installing an adapter version

- **FR-013**: An administrator MUST be able to install an adapter version through the Sync API and through the
  CLI, from a source archive, from an adapter source (FR-061) or from a prebuilt adapter file. Sync MUST store the
  adapter file where every worker can read it, and MUST record the adapter name, the version, the checksum, the
  declaration, the origin, the account and the time.
- **FR-014**: An adapter version MUST NOT change. Installing the same name, version and checksum again MUST NOT
  store another file. Installing the same name and version with another checksum MUST be refused with
  `adapter-version-exists`.
- **FR-015**: Sync MUST refuse an adapter file, name the cause, and make no version active, when:
    - the declaration is missing, cannot be read, or has a format version that this Sync release does not read
    - the file needs a version of a provided library that this Sync release does not provide
    - the file was built for another Python version or processor type than this Sync release runs on
    - the file contains a module with the name of a module that Sync or a provided library has
    - the adapter does not support this Sync version
    - the file is larger than the limit of the deployment
    - the file contains something that would run or be imported without the adapter asking for it, or a file
      that no carried library and no part of the adapter accounts for
    - the declaration names a reserved name (FR-020), except a prebuilt file with the option `allow_reserved_name`
    - the package of the adapter holds compiled code (FR-067)

  These checks apply to a prebuilt file and to a file that a build job produced.
- **FR-016**: Any account MUST be able to list the adapters and view one adapter version with its declaration.
  The list and the adapter page MUST show the active version of each adapter and its origin: "from the Sync
  image", or "installed by an administrator" with its source (a source archive, an adapter source with its tag or
  commit, directory and commit SHA, or a prebuilt file). They MUST show the kept versions, and the configurations
  whose source names the adapter.

#### Who may act

- **FR-017**: Only an account with the administrator level MUST be able to install or activate an adapter
  version, remove a kept version, or manage an adapter source. *Changed on 2026-12-02 (second session): the
  package index setting is removed; the deployment sets the build network of the build worker (FR-068).*
- **FR-018**: *Removed on 2026-11-30 (decision F): Sync no longer verifies a signature of OpsMill.*
- **FR-019**: *Removed on 2026-11-30 (decision F): the setting that allowed files without a signature,
  `INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS`, is removed.*
- **FR-020**: An install under the name of an adapter that the Sync image carries MUST be accepted only from an
  adapter source whose address is the OpsMill repository (`https://github.com/opsmill/infrahub-sync`), at a release
  tag of that repository, and Sync MUST record the commit that the tag resolves to. A commit identifier alone MUST
  NOT be accepted for a reserved name. A source archive or another adapter source under a reserved name MUST be
  refused with a message that names the reserved name. A prebuilt file under a reserved name MUST be refused with
  that message unless the administrator gives the explicit option of the install of a prebuilt file
  (`allow_reserved_name`, `--allow-reserved-name`); with it, Sync MUST accept the file, record "prebuilt file under
  a reserved name" in the history entry and in the event, and warn, and the administrator takes the origin of the
  file on trust. The names are those of the list that the image build wrote. The names `infrahub` and
  `genericrestapi` are part of Sync and are never installed, with or without the option. *Reinstated with a new
  rule on 2026-11-30 (second), and changed by the third session; before, the rule concerned files without a
  signature. Changed on 2026-12-01: the option of a prebuilt file (option B).*
- **FR-021**: Each install, activation and removal of a kept version, each automatic removal of a file (FR-058),
  each change of an adapter source, and each refusal of one of these actions, MUST
  be written to the audit record with the account, and for an adapter version with the adapter name, the version
  and the checksum. An install, an activation and a removal MUST carry a reason given by the administrator, as
  changes to a configuration do today. No audit record holds a token or a password. *Changed on 2026-12-02
  (second session): the changes of the package index setting are removed with the setting.*

#### Configurations and runs

- **FR-022**: A configuration MUST name an adapter through its source, and MUST NOT name an adapter version. A
  configuration version MUST be validated with the active version of the adapter that its source names when it is
  registered, and MUST be refused when there is an error finding. A new configuration version MAY name another
  adapter than the earlier one.
- **FR-022a**: Sync MUST record each adapter version that a configuration version was validated with.
- **FR-022b**: A source that names `infrahub` or `genericrestapi` uses the adapter of the Sync package. Sync MUST
  NOT record or load an adapter version for it.
- **FR-023**: Each run that loads a source adapter from an adapter file MUST record the adapter name, version and
  checksum it used, and `runs show` MUST display them.
- **FR-024**: Sync MUST refuse to register or validate a package that sets `source.adapter` or
  `destination.adapter`, with a finding that names the setting.
- **FR-024a**: A configuration version registered before this release that sets one of them MUST stay readable.
  Sync MUST refuse its runs before any read, and an install or an activation MUST list its configuration as not
  valid, with the same finding and with the statement that a new configuration version without the setting is
  needed.
- **FR-025**: A package that names an adapter with no active version MUST be refused at registration with the
  `missing-adapter` finding, and the caller MUST be able to read that finding.

#### Loading an adapter for a run

- **FR-026**: The process of a run MUST load only the version of its adapter that is active when the run starts,
  and only when the configuration version of the run was validated with that adapter version.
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
  an install or an activation by an administrator repairs the cause (the repair list of the code), the schedule
  MUST say that it waits for an install or an activation; for any other cause, including
  `adapter-version-not-validated`, it MUST NOT suggest one.
- **FR-027**: Before any read from the source, and before the process holds a credential of the source, the
  process of a run MUST verify the checksum of the adapter file against the recorded checksum, MUST verify that
  the adapter supports this Sync version and that this Sync release still provides the libraries the adapter
  requires, and MUST verify that the file fits the platform of the worker. On a failure the run MUST be
  refused, and the reason MUST name the adapter version and the cause.
- **FR-028**: The adapter of one run MUST NOT be visible to another run. Two runs at the same time MUST be able
  to use adapter files that carry different versions of the same library.
- **FR-029**: The adapter MUST NOT be delivered through Prefect. The rule that the worker admits only the fixed
  service command, and trusts no data of the Prefect server, MUST stay as it is.
- **FR-030**: Loading an adapter for a run MUST NOT need a package index or any address outside the deployment.
  Only the download step of a build job reads a package index (FR-073).
- **FR-030a**: The worker MUST unpack an adapter file below the directory that
  `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` names, when it is set. The release Compose file MUST give the worker, and
  no other service, one memory-backed mount for that directory that allows loading compiled code and has a
  size limit, and MUST keep its other writable mounts as they are. Before it unpacks a file with compiled
  code, the worker MUST check that the directory allows loading compiled code. When it does not, the run MUST
  be refused with `adapter-unpack-dir-noexec` before any member is written, and the message MUST name
  `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`.
- **FR-030b**: For each run that loads a registered adapter, the worker MUST log one line with the time of
  each loading step that completed: read, hash, unpack and import. When the worker uses an unpacked copy
  (FR-030c), the line MUST also say whether the run reused the copy, and give the time of its verification; a
  run that reused the copy has no unpack time. A refused run MUST also log the line, with
  the steps that completed and the cause code. A stored package that sets `source.adapter` is refused before
  any loading step starts (FR-024a), and logs no line. The line MUST NOT hold a value of a setting, a member
  name or content of the file.
- **FR-030c**: When `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` is set, the worker MUST keep one unpacked copy of each
  adapter file below it, named by the checksum of the file, and MUST NOT unpack the file again for a run that
  finds a copy that matches the file. Before each run that uses a copy, the worker MUST compare it with the
  adapter file that the run has just verified: the files and directories, their modes, and the size and the
  content of each file. The expected values MUST come from that file, not from a record kept on the worker
  (research R24). A copy that differs MUST be removed and unpacked again, and the worker MUST log the
  difference as a category, without a member name. A copy that a run uses MUST NOT be removed; a run that
  finds such a copy changed unpacks the file for its stage only. Before it makes a new copy, the worker MUST
  remove unused copies, the one used least recently first, until the copies and the new one fit within
  `INFRAHUB_SYNC_ADAPTER_UNPACKED_MAX_BYTES`. The copies can exceed that limit while runs use them, and until
  the next copy is made.
- **FR-030d**: A disk error while the worker writes, reads or removes in the unpack directory MUST refuse the run
  with `adapter-unpack-dir-error`. That cause names a condition of the deployment: it MUST NOT be in the repair
  list of FR-026c (decision 3).
- **FR-030e**: A stored declaration that the process of a run cannot read MUST refuse the run with
  `adapter-declaration-unreadable`, which MUST be in the repair list of FR-026c (decision 3).
- **FR-030f**: A store error, a database error or an internal Sync error during the loading step MUST stay an
  ordinary failure with no adapter cause code. Its failure record and the run log MUST hold the class of the
  error and MUST NOT hold its message (decision 3).

#### A new deployment and a start

- **FR-031**: A new deployment MUST have one active version of each maintained adapter file, with no action from
  the administrator and no internet access.
- **FR-032**: At each start, for each adapter version that the image carries (decision E):
    - when the adapter has no active version, or its active version cannot run under this Sync release (it does
      not support this Sync version, or it requires a library version that this release does not provide), the
      start MUST install and activate the image's version, validate and warn as an install does (FR-052, FR-053),
      and record the activation in the history as an action of the start;
    - otherwise the start MUST add the image's version as a kept version that is not active, and MUST NOT
      activate it;
    - the start MUST NOT add again a version that has a row, in any state, so a version that an administrator
      removed is never added again.
- **FR-032a**: A start MUST install or add only a file whose checksum the list that the image build wrote
  (`/opt/infrahub-sync/image_adapters.json`) names. A file that a derived image or a mounted directory adds MUST
  NOT be installed or added by a start. No setting changes where the start reads that list (decision 4).
- **FR-033**: *Removed on 2026-11-30 (decision A): every configuration uses the active version of its adapter, so
  no configuration "uses no adapter version".*
- **FR-034**: At each start, Sync MUST report:
    - each active version that cannot run under this Sync release, with the number of configurations whose
      source names the adapter
    - each adapter whose kept version that a start added is newer than its active version: a newer maintained
      version is available (decision E)
    - the configurations that are not valid with the active version of their adapter
- **FR-034a**: `GET /api/health` MUST report the facts of FR-034 as its `adapters` check. Without sign-in it MUST
  show only the status and the counts; with sign-in it MUST add the adapter names, the versions and the cause
  codes. It MUST NOT show the identifier or the name of a configuration (decision 5).

#### Moving configurations to another adapter version (removed)

- **FR-035**: *Removed on 2026-11-30 (decision A): there is no move. An install (FR-051 to FR-055) or an
  activation (FR-056) changes the active version for every configuration.*
- **FR-036**: *Removed on 2026-11-30: replaced by FR-052, which validates the same configuration versions.*
- **FR-037**: *Removed on 2026-11-30: no configuration holds an adapter version.*
- **FR-038**: *Removed on 2026-11-30: replaced by the activation (FR-056).*
- **FR-039**: *Removed on 2026-11-30: replaced by the warning of FR-053.*
- **FR-039a**: *Removed on 2026-11-30: replaced by FR-055 (`--check`).*
- **FR-040**: *Removed on 2026-11-30: an install changes the adapter of every configuration (decision A).*
- **FR-041**: *Removed on 2026-11-30: there is no move to start again.*
- **FR-041a**: An install or an activation MUST NOT start a stopped schedule again. Starting it is an action of
  the administrator.

#### Removing a kept version

- **FR-042**: An administrator MUST be able to remove a kept version that is not active, including one that a
  start added. The removal MUST remove its file from the object store and keep its row and its history entries.
  A removal and an activation of the same version at the same moment MUST NOT both succeed.
- **FR-043**: Sync MUST refuse the removal of the active version, with a message that names `adapters activate`
  and the install as the ways to change the active version.
- **FR-044**: After a removal, earlier runs MUST still show the adapter name, version and checksum, earlier
  configuration versions MUST still show the adapter name and version they were validated with, and the history
  MUST still show the entries that name the version.

#### Building and releasing an adapter file

- **FR-045**: `infrahub-sync adapters build` MUST run the build code of FR-081 on the computer that runs it, with
  no Sync API, to produce the adapter file of an adapter project for a target that the command names: the processor
  type (`--platform`) and the Python version (`--python-tag`) of the Sync image. Its result is installed as a prebuilt adapter file at a site with no network. *Changed on
  2026-11-30 (fourth session): it no longer runs `uv export`, `uv build` or a build backend.*
- **FR-046**: The build command MUST refuse to produce a file that the install would refuse. It MUST NOT import the
  adapter: the first import is in a run (FR-064). *Changed on 2026-11-30 (fourth session): the load check is
  removed with the second build path.*
- **FR-047**: Releasing one maintained adapter MUST NOT change the Sync version or release another adapter. It
  MUST produce a release tag of the OpsMill repository, the PyPI package `infrahub-sync-<name>` of that version,
  published by the same release mechanism that publishes `infrahub-sync` from a tag, and a GitHub release at that
  tag with the prebuilt adapter files attached: one file for each processor type of the image (linux/amd64 and
  linux/arm64), for the Python version of the image, or one `py3-any` file when the adapter carries no compiled
  library. Administrators install it from an adapter source at that tag, install the attached file at a site with
  no network with the option `allow_reserved_name` of the install of a prebuilt file (FR-020, decision of
  2026-12-01), or wait for the next image.
- **FR-048**: Every other adapter command (install, activate, list, show, history, remove, sources)
  MUST be a Sync API client command, as every other CLI command is. *Changed on 2026-12-02 (second session): the
  package index commands are removed.*
- **FR-048a**: Each adapter project MUST declare Python 3.11 to 3.13. `invoke adapters.lock` MUST write each
  project lock with each library that Sync provides at the version that Sync provides (decision 8).

#### One active version, the install and the activation

- **FR-051**: Each adapter that has an installed version MUST have exactly one active version. Every run of a
  configuration whose source names the adapter MUST load the version that is active when the run starts (FR-026).
- **FR-052**: An install MUST validate, with the declaration of the new version, the latest configuration version
  of every configuration whose source names the adapter, and each configuration version that a schedule that is
  not deleted names. It MUST record each validation that has no error finding (FR-022a).
- **FR-053**: When the adapter file passes the checks of FR-015, the install MUST make the new version active
  whatever the findings of FR-052, and its answer MUST warn with each configuration that is not valid with the new
  version: the configuration, the configuration versions that are not valid, the schedules that name them, and
  the findings. A finding MUST NOT hold a value of a setting.
- **FR-054**: A run of a configuration version that is not valid with the active version MUST be refused as FR-026a
  states, until a configuration version that is valid with it is registered and, when a schedule names the
  earlier version, the schedule is changed to name the new one. The administrator MUST NOT need any adapter action
  for this.
- **FR-055**: `--check` on an install or an activation MUST report the same warning as FR-053, MUST change no
  active version, and MUST store no version, no file and no history entry. For a source archive or an adapter
  source, `--check` MUST read the declaration, validate the configurations, run no build, and say that the
  libraries were not checked. For an adapter source it runs on a worker as a job, and only the record of that job
  is stored, marked as a check (third session of 2026-11-30). In prebuilt-only mode (FR-068a), `--check` on a
  source archive or an adapter source MUST be refused as the install is, because a check of an adapter source
  reads the repository over the network. `--check` on a prebuilt file and on an activation MUST still run.
  *Changed on 2026-12-02 (second session): the first session of 2026-12-02 let a check run with the value `none`
  of the package index setting, which is removed.*
- **FR-056**: An administrator MUST be able to activate any kept version, earlier or newer than the active one,
  including a version that a start added, with `adapters activate <name> <version>`. An activation MUST be
  validated and warned as an install is (FR-052, FR-053), MUST be recorded in the history with the account, and
  MUST need no build and no address outside the deployment.

#### History and kept files

- **FR-057**: Sync MUST record each install, each activation and each activation by a start (FR-032) in the
  history of the adapter, with the version, the checksum, the account (or the start), the time, the reason and the
  source. For an adapter source the source MUST hold the name and the address of the adapter source, the tag or
  commit that the request named, the directory, and the commit SHA that was built. A history entry MUST NOT be
  changed or removed, also after the file of its version is removed.
- **FR-058**: Sync MUST keep, for each adapter, the files of the five versions that were installed or added most
  recently, including the versions that a start added, and the file of the active version in addition: at most six
  files. It MUST remove the file of an older version automatically, the oldest first. Sync MUST NOT remove the
  file of the active version.
- **FR-059**: Any account MUST be able to view the history of an adapter.

#### Installing from source

- **FR-060**: `infrahub-sync adapters install DIRECTORY` MUST pack the project into a source archive and send it to
  the Sync API. The archive MUST hold `pyproject.toml`, `uv.lock`, the declaration `infrahub-sync-adapter.json`
  and the package code of the adapter. A project without `uv.lock` MUST be refused, by the CLI before it sends
  anything and by the Sync API.
- **FR-061**: An administrator MUST be able to install from an adapter source (FR-072): the request names the
  adapter source, a tag or a commit, and an optional directory of the repository. The request MUST NOT carry a
  token. SSH is not supported in 3.0 (decision J).
- **FR-062**: The Sync API MUST store the source and MUST NOT build it. The build worker (FR-068c) MUST build it as
  a build job with the states `waiting`, `building`, `built` and `failed`. `infrahub-sync adapters install` MUST wait for the end
  of the build job and of the install, and print the state of the build job and the result of the install,
  including the warning of FR-053. A build job that ends `failed` MUST name its cause and MUST NOT change the
  active version.
- **FR-063**: A prebuilt adapter file MUST stay accepted through the same install, validation, history and
  activation, with no build job. It is for a site with no network (fourth session of 2026-11-30).

#### The build

- **FR-064**: No code of the adapter project MUST run during a build: no build backend, no import of a module of
  the project or of a library, and no script (decision D). The first import of the adapter happens in a run,
  through the loading checks of FR-027.
- **FR-065**: A build MUST take each library that the lock of the project records for the target from a wheel,
  checked against the SHA-256 that the lock records, downloaded from the package indexes that the build network
  settings of the worker name (FR-068). A library that the package index holds only as a source distribution MUST
  make the build job fail with a message that names the library.
- **FR-066**: A project MUST NOT be able to add a package index or a file location to a build. A build MUST NOT
  read the package indexes that the lock names, `[tool.uv]` tables or `uv.toml`. A project that states
  `installer-arguments` in `[tool.infrahub-sync.adapter-build]` MUST be refused with a message that names the key
  and the worker setting `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` as the way to add an index. *Changed on 2026-12-02
  (second session): it named the additional indexes of the package index setting.*
- **FR-067**: A build MUST copy the code of the adapter as files from the package that the declaration names, and
  MUST NOT run the build backend that `pyproject.toml` names. An adapter whose own package holds compiled code is
  not supported in 3.0: the build MUST refuse it, and the install MUST refuse a prebuilt file whose adapter package
  holds compiled code (fourth session of 2026-11-30).
- **FR-067a**: The build process MUST start with an empty environment: no setting, secret or credential of the
  worker. It MUST have no network access and no credential. Its time limit MUST end every process that the build
  started.
- **FR-067b**: The adapter file that a build job produces MUST pass the checks of FR-015 before it can become
  active.
- **FR-073**: The worker MUST download and check the wheels of a build in a step of its own, before the build
  process starts. Only that step, and the read of an adapter source, reach the network: the download step reads
  the main index and the additional indexes that the build network settings of the worker name (FR-068), and the
  file addresses that they return, directly or through the proxy of FR-073a. For each library, the download step
  uses the index that its `uv.lock` entry names when that address is the main index or an additional index of the
  settings; otherwise it uses the main index, and when the main index does not hold the locked file, each
  additional index in its order; the SHA-256 values of `uv.lock` bind every file. The build process still has no
  network and no setting. The download step takes a target, the processor type and the Python version: the build
  job of a worker targets the platform and the Python version of that worker, and `adapters build`, the image stage
  and the release workflow name theirs. The download step MUST NOT pass a credential to code of the project.
  Each `uv` process of the download step and each `git` process that reads an adapter source MUST start with an
  environment built for it, which holds only the values that FR-073a lists and nothing else of the worker's
  environment. A credential MAY be in that environment only for the one process that needs it: the user name and
  the password of one index for the `uv` process that reads that index, and the token of the adapter source for
  the `git` processes that read it. A credential and a proxy address MUST NOT be in any other environment, the build
  process included, nor in an image, a log or a record, and the output of `uv` and `git` MUST be redacted of them
  (first session of 2026-12-02). *Changed on 2026-12-02 (second session): the indexes come from the worker's
  settings in place of the package index setting, and the environments of `uv` and `git` hold the proxy values.*
- **FR-073a**: The build worker MUST read the proxy and the certificates of a build from its own environment, which
  the deployment sets, when it starts, and MUST NOT need an image rebuild for a change of them. The proxy variables
  and the certificates are on every worker, sync and build (FR-068c):
    - the proxy: each of `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY`, `https_proxy`, `http_proxy` and `no_proxy` that
      the worker's environment sets, copied with the same name and value into the environment of each `uv` process
      of the download step and of each `git` process that reads an adapter source. No other proxy variable is
      passed. The worker MUST NOT check or change the values, and MUST treat each as a secret in a log, because a
      proxy address can hold a user name and a password;
    - the certificates: the bundle of the public certificate authorities and of the files of
      `INFRAHUB_SYNC_CA_CERTIFICATES`, which the worker reads from `INFRAHUB_SYNC_CA_DIRECTORY` when it starts, given
      to `uv` as `SSL_CERT_FILE` and to `git` as `GIT_SSL_CAINFO`, so that a mirror, a repository or a proxy with a
      certificate of an internal certificate authority can be used.

  `adapters build`, the image stage, CI and the release workflow run the same download step, and pass the proxy
  variables of their own environment in the same way. A test MUST prove that a proxy and a certificate bundle reach
  both `uv` and `git`, with a local proxy that both programs use. *Added on 2026-12-02 (second session).*
- **FR-074**: A build job whose worker disappears MUST end `failed` with its own cause code. No other worker MUST
  take it; the administrator sends the install again. The liveness checks read the workers of the build pool
  (FR-068c, second session of 2026-12-02).
- **FR-075**: A build request whose lock takes a library that the adapter file would carry from a local path MUST
  be refused. A source archive MUST be refused when it is sent (`422 adapter-source-local-path`). An adapter source
  MUST end its build job `failed` with `adapter-source-local-path` when the worker reads the lock, before any
  download, because the Sync API reads no repository (session of 2026-12-02). The refusal MUST name the dependency
  and say to publish it to the package index. The path to Sync itself is not refused, because the image provides
  Sync and the file does not carry it.

#### The build network, prebuilt-only mode and adapter sources

- **FR-068**: The package indexes of every build MUST be settings of the build worker (FR-068c), which the
  deployment sets and the build worker reads when it starts. A worker that runs syncs MUST NOT have them:
    - `INFRAHUB_SYNC_BUILD_INDEX_URL`, the main index. Its default MUST be the public Python Package Index,
      `https://pypi.org/simple/`;
    - `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS`, the additional indexes, separated by spaces, in the order in which the
      download step reads them. Its default MUST be no additional index;
    - `INFRAHUB_SYNC_BUILD_NETRC_FILE`, the path of a netrc file that the deployment mounts from its secrets. The
      worker MUST read it when it starts, and MUST take for each index the `login` and the `password` of the
      `machine` entry whose name is the host of that index, compared without regard to letter case. Two indexes on
      one host share one entry. The worker MUST NOT use a `default` entry, and MUST NOT let `uv` read the file. With
      no file, no index has a user name or a password.

  Each address MUST be HTTPS, and MUST hold no user, no password, no query and no fragment; an address MUST NOT
  be named twice. A value that breaks a rule, or a netrc file that the worker cannot read, MUST end each build job
  that the worker takes with `adapter-build-worker-settings-invalid`, and the worker log MUST name the variable,
  never its value. A change of a setting takes effect when the worker starts again, with no image rebuild.
  *Changed on 2026-12-02 (second session): it was a setting of the Sync API that an administrator changed through
  the CLI or the API, with encrypted user names and passwords; later in that session, the settings moved to the
  build worker only. Changed on 2026-11-30 (second): it was a worker setting with a stored credential; the
  additional indexes are from the fifth session.*
- **FR-068c**: Build jobs MUST run only on a dedicated build worker, a worker service of its own that polls a work
  pool of its own:
    - the build work pool is named by `INFRAHUB_SYNC_BUILD_WORK_POOL` (default `infrahub-sync-build`). Bootstrap MUST
      create it as it creates the work pool of `INFRAHUB_SYNC_SERVICE_WORK_POOL`, and MUST apply a second deployment
      of the service flow bound to it. The Sync API MUST submit each build job, a check included, as a flow run of
      that deployment, so the orchestrator hands it only to a worker that polls the build pool;
    - the worker command takes `--role sync` (the default) or `--role build`. A `build` worker MUST admit only flow
      runs of the build deployment whose one parameter is `build_job_id`; a `sync` worker MUST admit only flow runs
      of the service deployment with no `build_job_id`. Each refuses any other flow run with its admission
      refusal, as today;
    - only the build worker MUST have `INFRAHUB_SYNC_BUILD_INDEX_URL`, `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` and
      `INFRAHUB_SYNC_BUILD_NETRC_FILE`. A `sync` worker MUST refuse to start when its environment sets one of them,
      with a message that names the variable and not its value;
    - every worker, sync and build, keeps the proxy variables and the certificates of
      `INFRAHUB_SYNC_CA_CERTIFICATES` (FR-073a), because runs need them and they are not secret;
    - the liveness checks of build jobs (FR-074) MUST read the workers of the build pool;
    - a deployment MUST contain the build worker service: the operator Compose file `docker-compose.yml`, the
      development stack `development/docker-compose.yml`, and the Kubernetes deployment (its documentation in this
      repository, and the chart of `opsmill/infrahub-helm`). A deployment in prebuilt-only mode (FR-068a) MAY leave it
      out;
    - when no build worker runs, a build job stays `waiting` and ends `failed` with `adapter-build-not-taken` after
      three time limits of a build, as today, and the active version does not change.

  *Added on 2026-12-02 (second session).*
- **FR-068a**: The Sync API MUST read `INFRAHUB_SYNC_SOURCE_BUILDS` when it starts. The setting takes the words of
  `INFRAHUB_SYNC_REQUIRE_APPROVAL` (`true`, `1`, `yes`, `on`, `false`, `0`, `no`, `off`, in any case), but unset
  MUST mean `true`; a value that is not accepted MUST stop the Sync API at start with a message that names the
  variable. With `false` (prebuilt-only mode):
    - `POST /api/adapters/install/source` and `POST /api/adapters/install/adapter-source` MUST be refused with
      `422 adapter-source-builds-disabled`, with or without `check`, before the body is stored. The message MUST
      name the prebuilt adapter file, `adapters build` and `POST /api/adapters/install/file`;
    - the release route of a build job (FR-069) MUST refuse every job with `adapter-source-builds-disabled`, a check
      included, so a job created before the change ends `failed` with that cause before any download;
    - `infrahub-sync adapters install DIRECTORY` and `adapters install --source`, with or without `--check`, MUST
      read the setting through the route of FR-068b and exit 1 with the message of the refusal before they pack
      or send anything;
    - the install of a prebuilt file, the activation, the adapter sources and every read route MUST work as with
      `true`.

  *Added on 2026-12-02 (second session).*
- **FR-068b**: `GET /api/me` MUST return `source_builds`, `true` or `false`, the value of FR-068a, to every
  signed-in account. `infrahub-sync whoami` MUST print it. *Added on 2026-12-02 (second session): `/api/me` already
  returns the deployment setting `approval_required`, and the Adapters page already reads it.*
- **FR-069**: The Sync API MUST release the token of an adapter source only to the `worker` account, only for a
  build job in the state `building`, only to a request that sends the worker identity that took the job, and only
  for the address stored with the value. The worker MUST ask for the access values of every build job, also of a
  job of a source archive, which has no value, so that FR-068a can refuse it. The worker MUST send the token to no
  other address and MUST discard it after the build. Every worker shares the one `worker` account and its token, so
  the worker identity is not a proof of which worker asks: a holder of the worker token who knows the worker
  identity of a job in the state `building` can receive its token. This is an accepted limit; a separate credential
  for each worker is out of scope (first session of 2026-12-02). *Changed on 2026-12-02 (second session): the user
  names and passwords of the indexes are no longer released; they are settings of the worker (FR-068). Changed on
  2026-11-30 (second): it was a stored credential that the install request named.*
- **FR-072**: An administrator MUST be able to create, list and delete an adapter source, and to change its token.
  An adapter source has a name, an HTTPS address and an optional access token. Listing it MUST show the name, the
  address and whether a token is set, never the token. A deletion MUST be refused while a build job of the adapter
  source is `waiting` or `building`.
- **FR-072a**: The token of an adapter source MUST be encrypted with the key that encrypts stored credentials, and
  MUST NOT appear in a response, CLI output, web page, log or record. The Sync API MUST NOT store a user name or a
  password of a package index. Stored credentials stay for the sources and destinations of a sync, unchanged.
  *Changed on 2026-12-02 (second session): the user names and passwords of the package index setting are removed
  with the setting.*

#### The Adapters page of the web interface

Decision of 2026-12-01, [adapters-page-decision.md](adapters-page-decision.md); the page is described in
[contracts/web-interface.md](contracts/web-interface.md).

- **FR-084**: The web interface MUST have an Adapters page that every signed-in account opens from the main
  navigation. It MUST list every adapter with its active version, where that version comes from, the account that
  activated it and when, and the number of configurations that name the adapter. A side column MUST filter the
  list by where adapters come from: all adapters, the Sync image, each adapter source, and the uploaded files
  (prebuilt files and source archives).
- **FR-085**: An administrator MUST be able, on the Adapters page and without leaving it:
    - to install an adapter version from an adapter source, at a tag or a commit and in a directory, with a check
      first or without a check;
    - to install a prebuilt file or a source archive from a `.zip`;
    - to update an adapter from its row. The row fills in the adapter source, the directory and the tag up to its
      version, so the administrator types only the version: for an adapter of an adapter source, its last tag
      without the version; for an adapter of the Sync image, the adapter source of the OpsMill repository at
      `adapters/<name>/`, or the release file of the adapter release; for an adapter of a file, the next `.zip`.

  *Changed on 2026-12-02 (second session): in prebuilt-only mode, FR-090a leaves only the prebuilt file.*
- **FR-086**: The page MUST read each `.zip` in the browser before it sends it. `pyproject.toml` and `uv.lock` at
  the root make it a source archive, sent to `POST /api/adapters/install/source`; a `*.dist-info` directory at the
  root makes it a prebuilt file, sent to `POST /api/adapters/install/file`. A `.zip` with neither, or with no
  `infrahub-sync-adapter.json` at its root, MUST be refused under the drop area before any request. The page MUST
  show the name and the version of the declaration and the active version that it would replace, and MUST check
  the `.zip` as soon as it is read. *Changed on 2026-12-02 (second session): in prebuilt-only mode a source archive
  is refused under the drop area (FR-090a).*
- **FR-087**: An administrator MUST be able to add an adapter source on the page. The page MUST fill in the name
  from the address with the rule of [adapters-page-decision.md](adapters-page-decision.md), and the administrator
  MUST be able to change it before saving. After the save, the new adapter source MUST be selected with its install
  form open. The token MUST be a password input, cleared after each answer, and shown on no page. "Add the OpsMill
  repository" MUST save the OpsMill repository in one press when no adapter source has its address.
  `infrahub-sync adapters sources create` without `NAME` MUST compute the name with the same rule, read the
  names taken from `GET /api/adapter-sources`, and print the name it used; one table of examples MUST test both
  implementations. *Changed on 2026-12-02 (second session): in prebuilt-only mode the page does not offer to add an
  adapter source (FR-090a); the CLI and the API still add one.*
- **FR-088**: A build job MUST stay visible while it runs and after it ends, also after another side entry is
  chosen and after a reload of the page. The page MUST keep the identifier of the job in its address and read
  `GET /api/adapter-builds/{build_job_id}` until the job is `built` or `failed`. It MUST show each stage with the
  time the job records for it (its request, the start of the build, its end), the cause of a failure, and the answer of the install, with the configurations that are not
  valid with the new version.
- **FR-089**: The page MUST send a prebuilt file under a name of the list of the image without the option
  `allow_reserved_name` first. After the refusal `adapter-name-reserved`, the page MUST offer the explicit choice
  "Install <name> from this file under its reserved name", which sends `allow_reserved_name=true` with a new
  idempotency key. The page MUST NOT offer it for `infrahub` or `genericrestapi`, for a source archive, or for an
  adapter source.
- **FR-090**: An account that is not an administrator MUST view the list and a side column built from the adapter
  sources that the active versions name (the name and the address that `GET /api/adapters` returns), with no
  install, update or add control, and a note to ask an administrator. The page MUST NOT request
  `GET /api/adapter-sources` for that account.
- **FR-090a**: When `source_builds` of `GET /api/me` is `false` (FR-068b), the page MUST install only prebuilt
  files:
    - it MUST NOT show "Install from <source>" on an adapter source, or "+ Add a source" in the side column, and an
      address with `entry=add` MUST show "All adapters";
    - the drop area MUST accept only a prebuilt file, and MUST refuse a source archive under the drop area, before
      any request, with "Building from source is turned off on this deployment";
    - Update of a row MUST offer only the drop area of a `.zip`, also for an adapter of an adapter source or of the
      Sync image;
    - the side column MUST still list the adapter sources of FR-084 and FR-090, which filter the list.

  *Added on 2026-12-02 (second session).*

#### The generic REST API adapter, PyPI and the image

- **FR-076**: `genericrestapi` MUST be part of the Sync package, next to the Infrahub adapter, as a provided
  library. `webex` and `peeringmanager` MUST import it from the Sync package and MUST NOT require
  `infrahub-sync-genericrestapi`.
- **FR-077**: OpsMill MUST publish each maintained adapter file's project to PyPI as `infrahub-sync-<name>`, in the
  same release as the image, by the same release mechanism that publishes `infrahub-sync` from a tag. An author who extends a maintained adapter MUST be able to declare the published
  package as an ordinary dependency with a version range, subclass it, and install the result under its own name.
- **FR-079**: The runtime image MUST hold the `git` and `uv` programs, each at a fixed version. Sync MUST NOT depend
  on a Git library in Python.
- **FR-081**: The build code of FR-064 to FR-067b and FR-073 MUST be the only code that builds an adapter file.
  Its callers MUST be the build job of the worker, the stage of the image build that builds the maintained adapters,
  CI (which builds every adapter project), `infrahub-sync adapters build` (fourth session of 2026-11-30), and the
  release workflow of the adapters, which builds the prebuilt files of FR-047. The option `local-projects` is
  removed. A caller other than the worker names its main index and its additional
  indexes itself; the worker takes them from its build network settings (FR-068). *Changed on 2026-12-02 (second
  session): the worker took them from the package index setting.*
- **FR-082**: The image build stage, CI and the release workflow of the adapters MUST pass the `urllib3-future`
  isolation index
  (`https://jawah.github.io/urllib3.future/isolation/simple/`) as an additional index, given by the caller, so that they build `ipfabricsync`
  with the one build code. A deployment whose build worker names only PyPI MUST still run the `ipfabricsync` version of
  the image; it needs that additional index in `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` only to build `ipfabricsync`
  from source (fifth session of 2026-11-30, changed on 2026-12-02, second session).

#### Development and tests

- **FR-070**: A bare `pytest` in the repository MUST run only the offline tests, through a marker expression in
  `addopts`. The smoke tests MUST skip when the container that publishes the API port belongs to another Compose
  project than the one that `invoke dev.smoke` names (decision 6).
- **FR-071**: `AGENTS.md` MUST label `adapters install` and `adapters activate` as needing human approval,
  `adapters install --check`, `adapters activate --check`, `adapters list`, `adapters show` and
  `adapters history` as safe, and `adapters remove` as needing human approval (decision 7, changed on 2026-11-30,
  second). It MUST label `adapters sources create`, `adapters sources set-token` and `adapters sources delete` as
  needing human approval, and `adapters sources list` as safe (third session of 2026-11-30). *Changed on 2026-12-02
  (second session): the labels of the removed `adapters package-index` commands go.*

- **FR-083**: The development stack MUST offer a package index of its own, in a Compose profile `package-index`
  that the `preview` and `demo` presets select. `invoke adapters.publish-local` MUST build the maintained adapter
  packages and write them, with a generated simple index (PEP 503), into that package index, and MUST be safe to run
  again. The `preview` and `demo` presets MUST set `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` of the worker to that
  index. The service MUST also publish the index on a port of the loopback address of the computer, so that an
  author can lock a project against it, with the development certificate authority bundle that `publish-local`
  writes. Nothing MUST be published outside the computer. The developer documentation of the development stack
  MUST describe the profile, the task and the demo flow (sixth session of 2026-11-30). *Changed on 2026-12-02
  (second session): `dev.demo` added the index as an additional index of the package index setting through the
  Sync API.*

#### Governance and documentation

- **FR-049**: Constitution principle III, which said that a new adapter MUST live in
  `infrahub_sync/adapters/<name>.py`, MUST be amended under the amendment rule of the constitution: a written
  proposal, a migration plan and a version increment. The amendment MUST be merged before, or with, the first
  change that moves an adapter out of the Sync package. *Done: record 0058, constitution 2.0.0.*
- **FR-049a**: Constitution principle VI MUST get a third exception, under the amendment rule, with the version
  2.1.0 to 2.2.0: the Sync API MAY store the access values of an adapter source and of the package index setting,
  and releases them only to the `worker` account, only for a build job in progress, and only to the address stored
  with the value; the build does not pass a value to code of the project, does not write it into the environment,
  an image, a log or a record, and discards it after the build. The amendment MUST be in this branch, with the
  first code that releases such a value, and MUST include the change of principle III of FR-049b.
  *Done: record 0064, constitution 2.2.0. FR-049c narrows the exception.*
- **FR-049c**: The third exception of constitution principle VI MUST be narrowed, under the amendment rule, to
  the access token of an adapter source: the Sync API no longer stores the user names and passwords of package
  indexes, which become settings of the worker (FR-068). The amendment needs a written proposal, the review and
  approval of a maintainer, and a version increment; the proposed increment is 2.2.1 to 2.3.0 (task T198), which
  the maintainer confirms. It MUST be merged with the change that removes the package index setting. *Added on
  2026-12-02 (second session).*
- **FR-049b**: Constitution principle III MUST say that `genericrestapi` MAY be part of the Sync package, as a base
  that other adapters build on, next to the Infrahub adapter. The change is part of the amendment of FR-049a, one
  version 2.1.0 to 2.2.0 (third session of 2026-11-30). *Done: record 0064, constitution 2.2.0.*
- **FR-050**: The developer documentation on adding and testing an adapter, and the page on local adapters, MUST
  describe the route of this specification and link to the author guide of FR-078.
- **FR-078**: A public guide for adapter authors outside OpsMill MUST exist in 3.0, separate from the developer
  guides. It MUST describe: the layout of a project, the provided libraries and `adapters.lock`, building from an
  archive or an adapter source, the build states and failures, `activate` and `--check`, extending a maintained
  adapter from PyPI under a new name, and what the build refuses, including the case of `ipfabricsync`: its source
  build needs the `urllib3-future` isolation index in `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` of the build worker, and a
  project cannot name an index itself (FR-082). *Changed on 2026-12-02 (second session): it named the package index
  setting.*
- **FR-080**: The operator documentation MUST say that only the download step of a build job and the read of an
  adapter source reach the network, and that limiting the network of the deployment is the job of the operator. It
  MUST describe the build network settings of the build worker (FR-068, FR-068c, FR-073a) and prebuilt-only mode (FR-068a), with
  the case of `ipfabricsync`: the version of the image runs with PyPI alone, and the isolation index is needed only
  to build it from source (FR-082). It MUST give two examples:
    - Compose: the build worker service (FR-068c) with the index settings in its environment and the netrc file as
      a Compose secret mounted in it only; the proxy variables and the certificates of
      `INFRAHUB_SYNC_CA_CERTIFICATES` on every worker; and `INFRAHUB_SYNC_SOURCE_BUILDS` on the Sync API service;
    - Kubernetes: the build worker Deployment; the index settings in a ConfigMap and the netrc file in a Secret,
      both given to the build worker only; the proxy variables in a ConfigMap given to every worker; and the
      certificates in a ConfigMap mounted at `INFRAHUB_SYNC_CA_DIRECTORY` on every worker, including a ConfigMap
      labelled `config.openshift.io/inject-trusted-cabundle`, into which OpenShift injects the trusted certificate
      bundle of the cluster.

  Both examples MUST say that `NO_PROXY` names the hosts that the worker and its runs reach without the proxy (the
  Sync API, the object store, the orchestrator, and the sources and destinations of syncs that are reached
  directly), and that a change of a setting takes effect when the worker or the Sync API starts again, with no image
  rebuild. Both examples MUST say that the workers that run syncs never get the netrc file or the index settings,
  and that a deployment with no build worker ends each build job with `adapter-build-not-taken`. *Changed on
  2026-12-02 (second session): the build network moves to the deployment, to the build worker only, and the
  examples are added.*

### Key Entities

- **Adapter**: a named connector to one system. After this change it has installed versions, one of which is
  active.
- **Adapter version**: one adapter file, with the adapter name, the version, the checksum, the declaration, the
  origin, the account that installed it and the time. It never changes. Its file is kept or removed; its record
  stays.
- **Active version**: which version of each adapter every run loads. An install, an activation or a start changes
  it. It is new.
- **History entry**: one install, activation or activation by a start, with the version, the checksum, the
  account, the time, the reason and the source. It is new and never changes.
- **Adapter source**: a Git repository that an administrator records with a name, an HTTPS address and an
  optional access token. It is new.
- **Build network settings**: the main package index and the additional indexes of the builds of the build worker, the
  netrc file of their user names and passwords, the proxy and the certificates, read from the worker's environment.
  They are not stored by Sync. *Changed on 2026-12-02 (second session): the package index setting of the Sync API
  is removed.*
- **Source builds setting**: whether the Sync API accepts installs from a source archive or an adapter source
  (`INFRAHUB_SYNC_SOURCE_BUILDS`). It is new on 2026-12-02 (second session).
- **Build job**: the work of a worker on one source archive or one adapter source at one tag or commit, with its
  state and, when it failed, its cause. It is new.
- **Capability declaration**: what one adapter version accepts and supports. It was an entry of a fixed table in
  the Sync package. It becomes data inside the adapter file.
- **Configuration**: it exists today and is not changed. Its source names the adapter.
- **Configuration version**: it exists today and stays immutable. Sync records each adapter version it was
  validated with.
- **Schedule**: it exists today and is not changed. Its runs use the active version of the adapter.
- **Run**: it exists today. It gains the adapter name, version and checksum it loaded.
- **Provided libraries**: the list of third-party libraries and versions of one Sync release. It is new as
  published information.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: An administrator makes a released fix of a maintained adapter available to every configuration
  that names the adapter with one install command, with no change of the Sync image and no restart of a service.
- **SC-002**: For each maintained source adapter that loaded before this change, a plan built from the same
  recorded source and destination data is identical before and after this change. The IP Fabric and Slurp'it
  adapters, which did not load before, load and build a plan from recorded data.
- **SC-003**: In a new deployment without internet access, a team runs its first plan with a maintained adapter
  after zero adapter actions.
- **SC-004**: 100% of runs that read a source through an installed adapter record the adapter name, version and
  checksum they used.
- **SC-005**: A file with a checksum that does not match is refused in 100% of cases before any code from it is
  loaded.
- **SC-006**: No conflict of library version or of platform is first reported by a run. Each is reported by the
  install, by the build job or by the build command.
- **SC-007**: The Sync package and the Sync image contain zero vendor clients outside adapter files, except
  `prometheus-client`. Prefect requires it, so Sync provides it and the Prometheus adapter file does not
  carry it (product owner decision, 2026-11-26).
- **SC-008**: Loading an adapter adds less than 5 seconds to the first run on a worker, and less than 1 second to
  later runs of the same adapter version on that worker.
- **SC-009**: Releasing one maintained adapter changes the version of that adapter only.
- **SC-010**: An administrator installs an adapter from a source archive with one command, and the next plan of a
  configuration that names the adapter loads the installed version.
- **SC-011**: An activation of a kept version completes in a deployment whose outbound network access is closed.
- **SC-012**: A test project whose build backend and whose modules write a marker file when they run leaves no
  marker file after a build.
- **SC-013**: In 100% of builds from a private adapter source or through a package index with a password, the
  token, the password and the proxy address appear in no response, CLI output, log line or record. The token is
  sent to no other address than the one stored with it, and the password to no other host than the host of its
  index. *Changed on 2026-12-02 (second session): the password comes from the netrc file of the worker.*
- **SC-014**: No run of a configuration version that is not valid with the active version reads its source.
- **SC-015**: `GET /api/health` without sign-in shows no adapter name, version or cause code.
- **SC-016**: 100% of installs under a reserved name that do not come from a release tag of the OpsMill
  repository are refused before anything is stored, except an install of a prebuilt file with the explicit option
  `allow_reserved_name`, which is recorded as "prebuilt file under a reserved name" in its history entry and its
  event. 100% of installs under `infrahub` or `genericrestapi` are refused. *Changed on 2026-12-01.*
- **SC-017**: An administrator adds an adapter source and installs an adapter from it in one visit of the Adapters
  page, with no other page and no CLI command. 100% of `.zip` files that are neither a prebuilt file nor a source
  archive are refused on the page with no request to the Sync API. *Added on 2026-12-01.*
- **SC-018**: A build worker that reaches the network only through a proxy, and trusts a mirror only through a
  certificate of an internal certificate authority, builds an adapter from a private adapter source after a change
  of its deployment settings and a restart, with no image rebuild. *Added on 2026-12-02 (second session).*
- **SC-019**: In prebuilt-only mode, 100% of installs and checks from a directory or an adapter source are refused,
  by the CLI before any upload and by the Sync API before anything is stored, and 100% of source archives dropped on
  the Adapters page are refused with no request. *Added on 2026-12-02 (second session).*

## Assumptions

- "Refresh", in the words of the product owner, means installing a newer version. The earlier version stays
  kept until an administrator removes it or it falls out of the five most recent (FR-058).
- Stored credentials (`infrahub-sync credentials`) already serve any adapter name. The brief did not test this
  with a new adapter.
- No production deployment of 3.0 exists. A deployment of an alpha release is upgraded by the start rule
  (FR-032), and no migration of a released 3.0 deployment is needed.
- The limit on the size of an adapter file is a deployment setting with a default. The brief gives no value. The
  plan sets the default from the scratch space of the worker.
- The supported platforms are unchanged: the Python version and the processor types of the published Sync image.
  A worker builds for its own platform.
- An author who writes or changes an adapter tests it by installing it in a local development deployment, from
  its source or as a prebuilt file, and by running `plan`. This is also how CI runs the maintained adapters.
- The CLI always needs the Sync API, except for the build command and `configs convert`.
- A source build needs a build worker that can reach the package index, directly or through a proxy. A site with no
  network installs prebuilt adapter files (decision C), and can set prebuilt-only mode (FR-068a).
- Every worker uses the one `worker` account and its token. The Sync API releases the access values of a build job
  to a request of that account that sends the worker identity that took the job, so the worker identity is not a
  proof of which worker asks. This limit is accepted for 3.0; a separate credential for each worker is out of scope
  (FR-069, session of 2026-12-02).

## Dependencies

- [SYNC-108](https://opsmill.atlassian.net/browse/SYNC-108): the IP Fabric and Slurp'it adapters could not load
  before this change. SC-002 treats them apart for this reason, and FR-004 gives each its vendor client.
- [SYNC-208](https://opsmill.atlassian.net/browse/SYNC-208): only the NetBox adapter is run against a real
  service. SC-002 therefore compares plans from recorded data.
- [SYNC-193](https://opsmill.atlassian.net/browse/SYNC-193): FR-024 records and applies the refusal.
- The release process of this repository ([`RELEASING.md`](../../../RELEASING.md)) describes one version today.
  FR-047 and FR-077 need it to tag one adapter and to publish the adapter packages to PyPI.
- An administrator of PyPI must set up publishing for each package name `infrahub-sync-<name>` before the release
  workflow of FR-077 can publish it.
- `ipfabricsync` builds only with the `urllib3-future` isolation index as an additional index (FR-082); the image
  build and CI pass it, and a deployment adds it to `INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS` of its build worker only to
  build `ipfabricsync` from source.
- Principle VI of the constitution must be amended before a value of an adapter source is released (FR-049a), and
  amended again to remove the user names and passwords of the indexes from its third exception (FR-049c), after a
  maintainer reviews the proposed text.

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

## Open Questions

None block the plan after the fifth session of 2026-11-30. The questions of the earlier revisions are answered in the
sessions of 2026-11-30 under "Clarifications".

The question that the second session of 2026-12-02 opened, whether adapter code of a run may read the netrc file
and the index settings, is answered in the same session: a dedicated build worker holds them (FR-068c).
