# Research: Maintained adapters are registered, not built into Sync

Every decision below was taken from the code on `feature/v3-develop` at `d222c4d3` and from
[spec.md](./spec.md). Paths are relative to the repository root.

## R1. The adapter file is a zip archive of an installed tree

**Decision**: one adapter file is one zip archive. Its root holds:

- `infrahub-sync-adapter.json`, the capability declaration (R2)
- the adapter's own package, for example `infrahub_sync_netbox/`
- each third-party library the adapter needs and that Sync does not provide, laid out as an installer lays it
  out, with its `*.dist-info` directory

The file name is `<name>-<version>-<python tag>-<platform>.adapter.zip`, for example
`netbox-1.5.0-py3-any.adapter.zip` or `ipfabricsync-1.0.0-cp313-linux_x86_64.adapter.zip`. The name is for
people; Sync reads the name, the version and the platform from the declaration.

**Rationale**: Python imports from a directory with no install step, and `importlib.metadata` reads
`METADATA` and `WHEEL` from a `*.dist-info` directory inside a zip without importing the package
(`PathDistribution(zipfile.Path(file, "x.dist-info/"))`, checked on Python 3.11). So the Sync API reads
the libraries and their requirements from the stored bytes, and the run only unpacks.

**Alternatives considered**:

- A wheel plus a directory of wheels: the worker would need an installer and a resolution step at run
  start.
- An installed virtual environment: it carries Sync's own libraries, which is the conflict to avoid.
- A container image for each adapter: the brief rejected a second image.

## R2. The declaration is one JSON document, and it carries more than the dataclass

**Decision**: `infrahub-sync-adapter.json`, format version 1, with these fields
([contracts/adapter-file.md](./contracts/adapter-file.md) has the full shape):

- `format_version`, `name`, `version`, `sync_versions` (a version specifier)
- `python_tag`, `platform`
- `roles`, `allowed_settings`, `credential_setting_paths`, `incremental_extraction`
- `credential_fields`: how each credential setting maps to a field of a stored credential, including the
  tables by `auth_method`
- `rules`: a list of named rules that Sync applies; the only rule in format 1 is
  `relative-mapping-endpoints`
- `entry`: the import paths of the adapter class and of the model base
- `credential_environment_hints` and `request_error_modules`: two small per-adapter tables that live in the
  core today

**Rationale**: the research found three per-adapter tables in the core besides
`BUILTIN_ADAPTER_CAPABILITIES` (`infrahub_sync/configuration/capabilities.py:773`):

- `_FIXED_CREDENTIAL_FIELDS` and `credential_field_map` (`capabilities.py:886`, `:925`), which also read the
  `auth_method` tables in `configuration/conversion_authentication.py:48`. Six callers use them, in the API
  and in the worker.
- `ADAPTER_CREDENTIAL_ENV_VARS` (`infrahub_sync/execution.py:205`).
- `_REQUEST_ERROR_MODULES` (`infrahub_sync/service/failure_cause.py:215`).

If the declaration held only the fields of the dataclass, these tables would stay in the core and name
adapters that are no longer there. The spec lists "the settings that hold a credential"; the mapping is
the same fact in the detail the code needs. FR-007 is amended to say so.

The Python check `_validate_relative_rest_mapping_endpoints` (`capabilities.py:167`) becomes the rule
`relative-mapping-endpoints`. Sync keeps the code of the rule and applies it when a declaration names it.
The finding code, the severity and the location stay the same (FR-012).

The Infrahub adapter stays in the Sync package. Its declaration is the same JSON document, stored in the
package. Its two accessors and its lineage check stay code in Sync, selected by the name `infrahub`.

The declarations of `webex` and `msgraphsync` are new: no table holds their facts today, so they are
written from the adapter code and have no parity baseline. `msgraphsync` reads its credentials from the
environment today; it must take them from the settings that Sync releases, as the other adapters do,
before it can be declared.

**Alternatives considered**: a Python function that returns the declaration (pull request #445). Rejected
in the brief: the API would run adapter code.

## R3. Provided libraries come from the lock, and three checks use them

**Decision**: a build step writes `infrahub_sync/provided_libraries.json` from the environment that
`uv sync --frozen --extra service` installs: each distribution with its version, and its top-level module
names read from its `RECORD`. `uv.lock` alone does not hold module names. It ships in the Sync package
and is published as a release asset and in the documentation (FR-006). A test fails when the file differs
from the lock.

Registration and the build command run the same three checks on a file (FR-015, FR-046):

1. **No carried library is a provided library.** A `*.dist-info` in the file whose distribution name is on
   the list is refused.
2. **Every requirement is met.** For each `Requires-Dist` of the adapter and of each carried library:
   a provided library must satisfy the specifier with its listed version; any other library must be
   carried in the file. The refusal names the library, the required specifier and the provided version.
3. **No module name collides.** A top-level module or package in the file with the name of a provided
   module, of a module of the Python standard library, or `infrahub_sync`, is refused.

Three more rules close the ways around these checks:

- Every member of the archive is the declaration, a file of the adapter's package, or a file listed in the
  `RECORD` of a carried library. Any other member is refused.
- A `.pth` file, `sitecustomize.py` and `usercustomize.py` are refused. Appending a directory to the import
  path does not process `.pth` files, and refusing them keeps a later change of the loading step from
  doing so by accident.
- A carried library without a `*.dist-info` directory is refused, because its requirements cannot be read.
- A carried library whose `entry_points.txt` declares the group `infrahub_sync.adapters` is refused.

Three more points from the critique (E12):

- **Namespace packages.** Step 1 found that the Microsoft Graph file carries two libraries that install
  under `opentelemetry/`, a namespace that the provided library `opentelemetry-api` also uses, and that
  the file imports correctly (R23). The collision check is therefore refined: a top-level name collides
  when a provided library has it as a module or as a package with an `__init__.py`. When the provided
  library has it as a namespace package (a directory with no `__init__.py`), a carried library may add
  to it, and the check then refuses only a member whose path equals a path that a provided library
  installs. `provided_libraries.json` records, for each top-level name, whether it is a namespace and
  the paths below it.
- **Requirement markers** are evaluated for the Python version and the platform of the Sync image, which
  `provided_libraries.json` states, not for the computer that runs the build command.
- **A known limit.** A provided library that imports an optional module only when first used can find that
  module in the adapter file, because the directory is on the import path by then. The checks do not
  detect this. It changes the behavior of that one run only.

The library names, versions and requirements read from the file are stored with the adapter version
(data-model.md), so that the checks run again against the provided libraries of another Sync release
without reading the object: at each start (FR-034) and at run start (FR-027).

**Rationale**: no runtime code reads a list of versions today; the image holds `/opt/infrahub-sync/uv.lock`
and the installed `*.dist-info` directories only. A file generated at build time gives the same answer in
the API, in the build command on a laptop, and in the documentation.

**Risk, to be settled first (see the delivery order in plan.md)**: the IP Fabric client depends on
`niquests`, which depends on `urllib3-future`. `pyproject.toml:119-136` keeps the `ipfabric` extra out of
the image because `urllib3-future` replaces the `urllib3` module. Check 3 refuses exactly that. Whether
`urllib3-future` can be installed without the `urllib3` module name, and whether `ipfabric` then works,
is not known. A spike builds and loads the IP Fabric file before the rest of the work depends on it. If
it fails, the IP Fabric adapter cannot be delivered under one process for each run, and SC-002 must be
amended for it.

## R4. Platform and Python version

**Decision**: a file states `python_tag` and `platform`. A file with pure Python content states `py3` and
`any`. A file that carries compiled code states the tag of the Sync image, `cp313`, and one of
`linux_x86_64` or `linux_aarch64`. The tag of a file is `py3` and `any` when every carried `WHEEL` file states a pure tag.
Otherwise it is the interpreter tag of the Sync image, `cp313`, and the one platform of the compiled
libraries; a file with two different compiled platforms is refused. Step 1 found that the compiled
libraries of one file do not share one interpreter tag (`cp313-cp313`, `cp311-abi3` and `cp37-abi3` for
IP Fabric, R23), so the file does not take its tag from them: each of their tags must be one that the
target interpreter supports. Registration refuses a file whose tag or platform differs
from those of the Sync API process, and the run checks the same against the worker before it unpacks. Both
compare the tags of each carried library with the tags that the running interpreter supports
(`packaging.tags.sys_tags()`), so `manylinux` and `abi3` tags are handled by the library that defines
them. One adapter version holds one file, so a deployment whose workers run on two
processor types cannot use an adapter with compiled code.

**Rationale**: the image is `python:3.13-slim-bookworm` (`Dockerfile:8`), published for `linux/amd64` and
`linux/arm64` (`.github/workflows/ci-docker-image.yml:43`). The tags of the carried libraries are in their
`WHEEL` files, so the build command derives the tag of the file, and registration checks it without
trusting the declaration.

**Alternatives considered**: several files for one version, one for each platform. It doubles the registry
model for a case, mixed processor types in one deployment, that no source names.

## R5. Limits on an adapter file

**Decision**: two deployment settings with defaults: the file is at most 64 MiB, and it unpacks to at most
256 MiB and 40,000 members. The member default was 20,000 before step 1 measured the Microsoft Graph file
at 17,556 members (R23); it is doubled to leave room for a later version of those clients. Registration enforces the first while it reads the request and the others from
the archive directory before anything is stored. The run enforces them again while it unpacks.

**Rationale**: the scratch space of the worker is memory-backed (`docker-compose.yml:34-37`; the Helm
contract `dev/specs/018-helm-chart-kubernetes/contracts/rendered-release.md:17-21`), with no stated size.
The existing bounds for run bundles are 64 MiB and 1,024 members (`infrahub_sync/product_store/bundle.py:54-60`);
1,024 members is too few for a file that carries libraries. The checks of `extract_bundle`
(`bundle.py:224-255`: regular files only, no duplicate or case-colliding names, a staging directory renamed
into place) are reused. Compressed members are accepted, unlike run bundles, because a library tree
compresses well and the bound is enforced on the unpacked size.

The cache of archives in the worker (R10) is bounded too: a setting with a default of 256 MiB, and the
archive used least recently is removed first.

## R6. Where the file and its record are stored

*Superseded on 2026-12-07 by R27.*

**Decision**: the file is stored in the existing bucket under
`<prefix>/adapters/<name>/<version>/<sha256>/file`, written with `put(if_absent=True)`. Its record is a new
table `adapter_versions`. Three more new tables record the use: `configuration_adapters`, `configuration_version_adapters` and
`run_adapter_uses` ([data-model.md](./data-model.md)).

**Rationale**:

- Every key today belongs to a run (`infrahub_sync/product_store/store.py:6963-6980`), and only the worker
  writes objects. Adapter files need a namespace with no run, and a write from the API. The API process
  already holds the object store credentials and a client (`infrahub_sync/service/storage.py:307`).
- The product store refuses a database that lacks a column added later (`store.py:285-292`,
  `EarlierProductDatabaseError`). Spec 027 added only new tables for this reason. The same rule applies
  here: no column is added to `configuration_versions`, `product_runs` or `schedules`.
- `configuration_version_credentials` and `run_credential_uses` are the precedent for both side tables.

## R7. A removed version keeps its row

**Decision**: removal sets the state of the row to `removed` in one transaction with its event, and then
deletes the object. A failure between the two leaves an object that no row in the state `registered`
names; no run reads it, and registering the version again finds it. The row stays. A start
never registers a name and version that has a row, in any state. Registering a removed version again
requires the same checksum and sets the state back to `registered`.

**Rationale**: one mechanism covers FR-032 (not registered again), FR-044 (earlier runs still show the
version) and FR-014 (a version never changes).

## R8. Signature

**Removed on 2026-11-30 (decision F).** The signature check, the key list, the reserved names and
`INFRAHUB_SYNC_ALLOW_UNSIGNED_ADAPTERS` are removed. The adapter list shows the origin of the active version
instead. The text below records the earlier design.

**Decision**: a detached Ed25519 signature over the bytes of the file. It travels next to the file
(`<file>.sig`) and in the request header `X-Adapter-Signature`. The Sync package holds the list of OpsMill
public keys, each with a key identifier, so a key can be rotated. Sync records the signature state of an
adapter version as one of `opsmill` (a listed key verified it), `image` (bootstrap took it from the image)
or `none`.

**Rationale**:

- FR-018 needs verification without internet access. The keyless cosign signing used for the image
  (`ci-docker-image.yml:304`) needs a transparency log.
- `cryptography` is already in the `service` extra (`pyproject.toml:91`) and holds Ed25519. Verification
  runs only in the Sync API, so the base install needs no new dependency.
- Bootstrap registers a file with the signature state `image` only when its SHA-256 is in the list that the Sync
  package of that release holds (`infrahub_sync/image_adapters.json`, written when the image is built).
  A file that a derived image or a mounted directory adds is not in that list and is not registered
  (FR-032a). A development image writes the list from the files it builds, so CI needs no release key.
- A person who can replace the Sync package inside the image can already run any code in the deployment.
  The list does not defend against that, and nothing in this design depends on it doing so.
- The names of the maintained adapters are in the Sync package too
  (`infrahub_sync/maintained_adapters.json`). FR-020 refuses a file with no verified signature under one
  of them. Any other name is accepted for an unsigned file in this specification, so the test adapter
  `sample` can be registered in a development deployment.

**Not decided here**: who holds the private key. The plan assumes a GitHub Actions environment secret with
required reviewers. It is an open question in the spec.

## R9. The registration request

**Decision**: `POST /api/adapters` takes the bytes of the file as the body
(`Content-Type: application/zip`), with `Idempotency-Key` and the optional `X-Adapter-Signature`. The API
reads the body in chunks and stops with `413` at the size limit. Name and version come from the
declaration inside the file, never from the request.

**Rationale**: no route takes multipart or binary today, and no body limit exists
(`infrahub_sync/service/serve.py:392`). A raw body needs no new dependency; multipart would need one.

The mutation follows the stored-credentials routes (`infrahub_sync/service/credential_routes.py`,
`credential_actions.py`): the `manage()` dependency for the administrator level, a mutation receipt, and
an audit event in the transaction of the change. It needs a new receipt resource kind (the check
constraint and the SQLite triggers at `store.py:408-441`), a new event family `adapter` and a new related
resource kind (`infrahub_sync/product_store/models.py:755-757`).

## R10. Where a run loads its adapter

*Superseded on 2026-12-07 by R28 for the steps that read, check and unpack an adapter file. The place of the
loading step in the run stays.*

**Decision**: in `_worker_execution_context` (`infrahub_sync/service/flow.py:1015`), after the package
checksum check (`:1069`) and before the stored credentials are requested (`:1077-1080`), so that a run
whose adapter cannot be verified receives no credential value. Only when the scope of the stage is `both`, and only when the source is not the built-in
`infrahub` adapter. The step:

1. refuses when the stored package sets `source.adapter` (FR-024a)
2. reads the adapter version that the configuration uses (`configuration_adapters`), and refuses when
   there is none (FR-033)
3. reads the row of `adapter_versions`, and refuses when it is removed, when `sync_versions` does not
   include the running Sync version, when a stored requirement is not met by the provided libraries of
   this release, or when a tag of a carried library is not one that the interpreter of the worker supports
   (`packaging.tags.sys_tags()`)
4. when the configuration version has no validation row for that adapter version
   (`configuration_version_adapters`): validates it against the stored declaration, inserts the row when
   there is no error finding, and refuses with the findings otherwise (FR-026a)
5. reads the file from a cache in the worker (`/var/lib/infrahub-sync/adapters/<sha256>.zip`) or from the
   object store, and verifies size and SHA-256 in both cases
6. unpacks it into a directory of its own for this stage, under the path that the setting
   `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` names, by default the scratch directory of the stage, and removes it
   when the stage ends. Step 1 found that the scratch mounts of the Compose stack do not allow loading
   compiled code (`noexec`, R23). A file with compiled code therefore needs this path to be on a mount
   that allows it. Which mount the Compose file and the Helm chart provide is a decision of the product
   owner that is still open; until then only files without compiled code load in those deployments
7. appends that directory to the import path of the process
8. writes the row of `run_adapter_uses`
9. imports the classes named by `entry`, and refuses when a module was not loaded from that directory

It does its work once for each process. A `sync` calls the context twice (`flow.py:1311`, `:1477`); the
step runs at the first call, before the write lock of the configuration is taken, also when that call
builds no models.

The destination class is the Infrahub adapter of the Sync package. Registered runs import it by name and
never through an entry point, because entry points are read from every directory on the import path
(`infrahub_sync/plugin_loader.py:487-498`).

**Rationale**:

- This point runs inside the admitted child process, holds the configuration version, and comes before
  any adapter import and any read of the source. `apply`, `resume` and `verify` never load a source
  adapter (`runtime_schema/worker.py:58-60`), so they are not touched.
- The cache holds the archive, not the unpacked tree, and the run hashes it again. An adapter of an
  earlier run, which runs as the same user, therefore cannot change what a later run imports (FR-028).
  Hashing and unpacking a file of tens of megabytes is expected to take less than a second (SC-008); the
  quickstart measures it.
- The directory is appended, not prepended, so a module of Sync can never be replaced by the file. R3
  already refuses a collision.
- The worker reads the product database and the object store directly (`flow.py:329`), so nothing goes
  through Prefect and `_admission_refusal` (`service/worker.py:105`) is unchanged (FR-029).

For registered runs this step replaces `resolve_installed_adapter_class` and
`resolve_installed_model_base` (`infrahub_sync/plugin_loader.py:713`, `:728`). The research found that a
directory on the import path with a `*.dist-info` counts as installed for the provenance checks, and that
an entry point is tried before the built-in module. Keeping that resolution for registered runs would let
a carried library publish an adapter entry point.

## R11. The adapter version belongs to the configuration

**Replaced on 2026-11-30 (decision A) by R25.** A configuration names an adapter, and every run loads the
active version. `configuration_adapters` is no longer written or read. The validation rows of
`configuration_version_adapters` stay. The text below records the earlier design.

**Decision**: a new table `configuration_adapters` holds, for each configuration and role, the adapter
version in use. A second table, `configuration_version_adapters`, holds each pair of configuration version
and adapter version that validation accepted. A run needs both: the adapter version of its configuration,
and a validation row for its own configuration version with that adapter version. A move changes the first
table and adds rows to the second. No configuration version and no schedule is created or changed.

**Rationale**: `configuration_versions` has a unique index on `(config_id, package_checksum)`
(`infrahub_sync/product_store/store.py:193`), and `add_configuration_version` returns the existing version
for a known checksum (`store.py:4055-4057`). The first design of this plan put the adapter version into
the package of a new configuration version. The critique of 2026-11-24 found two defects in it:

- A move back to an adapter version used before builds content that the registry already holds, so the
  registry returns the earlier configuration version and the latest stays as it was.
- A package registered again without the field takes the newest adapter version, which changes the
  adapter of a configuration without a move (against FR-040).

With the version on the configuration, both disappear: a move back is one row changed, and a new
configuration version is validated with the version already in use (FR-022). A schedule pins a
configuration version (`schedules.registry_version`, `store.py:237`), and the adapter version is read at
run start, so a schedule follows the move with no change to it.

The rule "a run uses exactly what was validated" is kept by the validation rows, not by immutability of
one record.

**Alternatives considered**:

- The adapter version in the package (the first design). Rejected for the two defects above.
- A new configuration version for each move, with the unique index widened. It changes an index on an
  existing table, and schedules would still need to be changed one by one.

## R12. A move is one request with one result for each configuration

**Replaced on 2026-11-30 (decision A) by R25.** There is no move. An install and a rollback validate the same
configuration versions that a move validated (the latest, and each one that a schedule names), but they make
the version active whatever the findings, and warn. "Validated is defined once", "Which declaration each
reader uses" and "Findings stored by the worker" below still hold. The race of a new configuration version is
now with an install or a rollback, and `409 config-adapter-changed` keeps that meaning. The text below records
the earlier design.

**Decision**: `POST /api/adapters/{name}/versions/{version}/move`, with an optional list of configuration
identifiers and an optional `dry_run`. For each configuration, in one transaction:

1. lock the row of `configuration_adapters`, or the configuration when it has none
2. collect the latest configuration version and each version that a schedule that is not deleted names
3. validate each against the target declaration, unless a validation row already exists
4. when none has an error finding: insert the validation rows, set the adapter version of the
   configuration, and write the event

The response lists each configuration with its result, the configuration versions validated, the schedules
that name them, and the findings. A configuration that already uses the target reports `already-moved`
(FR-041). With `dry_run`, steps 1 to 3 run and nothing is written (FR-039a).

**Rationale**: validation without a branch reads no network, so 40 configurations take one request. One
transaction for each configuration gives the "moved or not moved" rule of the edge cases with no record
of a move in progress. A run that waits to start reads the adapter version at its own start (R10), so it
sees either the earlier version or the target, never a mix.

A stored version that sets `source.adapter` gives the finding `adapter-override-not-supported`, and its
configuration does not move (FR-024a).

From the critique (E9):

- The four steps are one new store method with one transaction. They do not reuse
  `add_configuration_version` or `update_schedule`, which each commit on their own.
- One event `adapter.moved` is written for each configuration, in its transaction, so a request that stops
  in the middle has recorded what it moved (FR-021).
- The request carries a `reason`, as configuration mutations do
  (`infrahub_sync/service/config_routes.py:770`).
- A request that was interrupted is sent again with a new `Idempotency-Key`. The same key returns the
  stored answer or `idempotency-in-progress`, as for every mutation.
- A configuration version that was not validated by a move, because nothing named it at that time, is
  validated when a schedule is created or changed to name it (FR-026b; `ScheduleService` already reads
  the version at `infrahub_sync/service/schedules.py:568`), and otherwise by its run (R10, step 4). So a
  move of a configuration that already uses the target has nothing to repair and reports
  `already-moved`.

From the second review (S1, S3, S4, S6):

- **A new configuration version can name the adapter version** (FR-022). `POST /configs/{id}/versions`
  takes an optional `adapter_version`. With it, one store transaction validates the new content with that
  adapter version, registers the configuration version, inserts the validation row and sets the adapter
  version of the configuration. This is the way out for a package that is valid for only one adapter
  version, and for a configuration registered before this release whose stored version sets
  `source.adapter`.
- **"Validated" is defined once**: `collect_findings` (`infrahub_sync/configuration/validation.py:610`),
  which is pure, plus the stored-credential check that registration runs inside its store transaction
  with the credential field map of the adapter (`infrahub_sync/product_store/store.py:3885`,
  `:3915-3929`; `credential_admission.py:134-137`). It does not include the read of the destination
  schema. Registration, the move, the schedule check and the run all use this one function.
- **Which declaration each reader uses.** Registration, the move and the schedule check read the
  declaration of the adapter version that the configuration uses, or of the target. The credential
  release (`infrahub_sync/service/credential_actions.py:605`) and the worker
  (`infrahub_sync/configuration/runtime.py:51`) read the declaration of the adapter version of the run.
  None of them reads the packaged declarations of source adapters after step 8.
- **A race.** The service validates a new configuration version before `add_configuration_version`
  commits on its own connection (`store.py:4000-4041`). A move between the two would record a validation
  for the earlier adapter version. The store method receives the adapter version that the service
  validated with, compares it under the lock of the `configuration_adapters` row, and answers a conflict
  when it changed.
- **Findings stored by the worker.** The API redacts findings with its own secrets
  (`infrahub_sync/service/config_routes.py:443-446`). The worker stores only the code and the location of
  each finding in the failure record, never a message.

## R13. Removal

**Changed on 2026-11-30 (decision B).** A removal removes the file of a kept version that is not active; it
is refused for the active version. No configuration holds a version, so the in-use query is removed. The files
of older versions are removed automatically (FR-058). The text below records the earlier design.

**Decision**: follow `delete_credential` (`infrahub_sync/product_store/stored_credentials.py:455`): lock the
row, query the configurations whose row in `configuration_adapters` names the adapter version, and refuse
with `409 adapter-version-in-use`, listing them and their schedules that are not deleted. A configuration
cannot be deleted (`infrahub_sync/product_store/configs.py:895`), so a configuration that is no longer
needed is moved before the removal.

A run in progress keeps its unpacked copy, so removing the object does not stop it. A run that has not
started reads the adapter version of its configuration at its start; removal is refused while a
configuration uses the version, so such a run never finds its version removed.

## R14. Configurations registered before this release

**Replaced on 2026-11-30 (decision E).** The first start with this release installs and activates the version
that the image carries for each maintained adapter, and validates and warns as an install does. The start
therefore decides which adapter version runs, which this section and the docstring of
`infrahub_sync/service/bootstrap.py` said that bootstrap must not do. Decision E changes that rule, and the plan
updates the docstring. The part on schedules (T085, T107, T108) still holds: no adapter refusal counts toward
the stop of a schedule (decision 2). The text below records the earlier design.

**Decision**: no backfill. A configuration with no row in `configuration_adapters` is refused at run start
with a reason that names the move, and the move accepts it. During the delivery, the same holds for a
configuration registered for an adapter before that adapter got its first registered version (plan.md
step 7): it has no row, and it is moved once. Each start reports those configurations
(FR-034), and the upgrade notes tell the administrator to move them before schedules run.

**Rationale**: the spec added a backfill at first start. The bootstrap module forbids it: its docstring
says the configuration registry is not an object that bootstrap converges, and that nothing there may
decide which package runs (`infrahub_sync/service/bootstrap.py:15-21`). The product store also states that
it does not upgrade a database in place. The move already exists, so the administrator has one action.

A schedule whose runs are refused several times can stop (spec 021, FR-032). Whether a refusal at this
point counts as a failed run of the schedule was not verified; the task that adds the refusal checks it.

**Verified by T085: yes, the refusal counts.** A scheduled run executes the stage `sync`, and the stage
loads the adapter at its first context (`infrahub_sync/service/flow.py:1154`). A refusal there ends the
execution as failed. The verdict of a scheduled run reads only the terminal state and the outcome of the
execution, not the cause of the failure (`_scheduled_run_verdict`,
`infrahub_sync/product_store/store.py:8777`), and the count is updated for every `sync` execution of a
scheduled run (`_SELECT_SCHEDULE_OF_ENDED_SYNC`, `infrahub_sync/product_store/store.py:957`;
`_settle_scheduled_run_end`, `infrahub_sync/product_store/store.py:3317`). So each refused start adds one
to the count, and the fifth (`MAX_CONSECUTIVE_FAILURES`, `infrahub_sync/product_store/models.py:1495`)
stops the schedule with the reason `repeated-failures`. The same holds for every cause of "Run refusals at
start", including an adapter version that no longer fits the Sync release after an upgrade. The test
`tests/service/test_earlier_configurations.py` runs five scheduled starts of a configuration with no
adapter version through the service flow and shows the count and the stop.

What this means for an upgraded deployment: a schedule of a configuration that needs a move stops after
five starts when the administrator has not moved the configuration. A move does not make the schedule
active again; the administrator resumes it. The behavior is recorded here and was not changed. The
upgrade notes must say to move the configurations before five scheduled starts pass, and the health check
`adapters` and the log lines at start (FR-034) show which configurations need the move.

**Changed on 2026-11-26 (decision of the product owner, T107 and T108).** A `sync` refused for its
adapter (`adapter_unavailable`) no longer counts: `_scheduled_run_verdict` returns `unchanged` for it, so it
neither adds one nor sets the count to zero. The refused run stays in the run list with its failure
record. While the latest run of an active schedule was refused and the configuration still uses the
adapter version that the run could not load, the schedule resource holds the name of the
configuration and the cause code: in `waiting_for_adapter_move` when the cause is one that a move
repairs (`ADAPTER_CAUSES_A_MOVE_REPAIRS`, `infrahub_sync/service/failure_cause.py`), else in
`refused_for_adapter`. A move still does not start a stopped schedule again.
`tests/service/test_earlier_configurations.py` now shows six refused starts that leave the schedule
active with a count of zero.

## R15. Bootstrap registers the files of the image

**Changed on 2026-11-30 (decisions E, F and 4).** The start installs, activates or adds the files of the image
by the rule of FR-032 ([contracts/adapter-file.md](./contracts/adapter-file.md)). It reads the list only at
`/opt/infrahub-sync/image_adapters.json`. A release image takes no `.sig` file and no
`adapters/release-lock.json`. The text below records the earlier design.

**Decision**: the image holds the files under `/opt/infrahub-sync/adapters/`, with a `.sig` when one
exists. A new bootstrap step, after the schema step and before the bootstrap record, registers each file
whose SHA-256 is in the list of the Sync package (R8) and whose name
and version has no row.

**Rationale**: bootstrap has the object store client and the projection
(`bootstrap.py:352-409`). Registering an adapter decides no configuration, so it does not cross the rule
quoted in R14.

**Which files a release image holds**: the released, signed files named in `adapters/release-lock.json`
(name, version, platform, SHA-256). A development or CI image builds the files from the source of the
commit. Each gets a development version that includes the first characters of its own SHA-256, so a
rebuilt image with changed source registers a new version and never meets `adapter-version-exists`. They
carry the signature state `image`. Two builds of the same version can
differ in bytes, and a registered version never changes (FR-014), so a release image must hold the same
bytes that the adapter release published.

## R16. Layout of the repository

*Superseded on 2026-12-07 by R32.*

**Decision**: `adapters/<name>/` holds one standalone project for each maintained adapter: its
`pyproject.toml`, its own `uv.lock`, its package `infrahub_sync_<name>`, its declaration, its tests and
its changelog fragments. The projects are not a uv workspace.

**Rationale**:

- A workspace resolves all members into one lock. The `ipfabric` and `slurpit` clients already conflict
  with the service profile (`pyproject.toml:175-180`), which is why they are separate extras today.
- A package name with the prefix `infrahub_sync_` cannot collide with a vendor package. The name in a
  configuration is unchanged (FR-003), because Sync reads it from the declaration.
- `peeringmanager` and `webex` depend on the `genericrestapi` project, and the build command carries it in
  their files (FR-005). `webex_client.py` moves with `webex`.
- `utils.py`, `rest_api_client.py`, `endpoint_records.py` and `references.py` stay in
  `infrahub_sync/adapters/`. With the public names of `infrahub_sync`, `configuration.credentials`,
  `cache.cursors`, `load_report` and `plan.models`, they are what adapters import from Sync. This
  specification lists that surface; documenting it for authors outside OpsMill is specification 2.
- `requests` stays a dependency of Sync (`service/failure_cause.py:25`). `urllib3` stays as a dependency
  of `requests`. `prometheus-client`, `pynetbox` and `pynautobot` leave the `service` extra, and the
  `ipfabric` and `slurpit` extras are removed. `prometheus-client` stays in the Sync image, because
  Prefect requires it (product owner decision, 2026-11-26).

## R17. The build command

**Replaced on 2026-11-30 (fourth session).** The build command described below, with `uv export`, `uv build`, the
build backend of the project, its load check, `installer-arguments` and `local-projects`, is removed. The build code
of the worker (R25) is the only build code; `infrahub-sync adapters build`, the image stage and CI call it. The text
below records the earlier design and the facts about `uv` that the build code still relies on.

**Decision**: `infrahub-sync adapters build DIRECTORY` runs with no Sync API. It installs the adapter
project and its requirements into an empty directory for the target tag and platform, with binary
distributions only, leaves out the provided libraries, writes the declaration with the derived tag and
platform, runs the three checks of R3, writes the archive in a fixed member order, and then loads the
adapter from the archive in a new process. It needs `uv` on the path, as the development workflow of this
repository already does.

**Decision of the product owner, 2026-11-28: the build installs the versions and the SHA-256 values of the
`uv.lock` of the project, from wheels only.** Until then the build let the installer choose versions from
the package index when it ran, with the versions that Sync provides as constraints, and did not read the
lock. Two builds of one commit could carry different libraries. `contracts/cli.md` states the rule in
full. The points that were decided while it was implemented:

- **Which libraries the file carries.** The libraries that the lock records for the requirements of the
  project, without `infrahub-sync` and the libraries that Sync provides, and without what only those
  require. `uv export --locked` writes that list, with `--prune` for `infrahub-sync` and for each provided
  library that the lock holds.
    - Why the requirements of a provided library are not followed: Sync provides them at its own versions.
      The lock of `adapters/ipfabricsync` records `python-dateutil` 4.0.0, which requires `tzdata`. Sync
      provides `python-dateutil` 2.9.0.post0, which does not. Leaving out the provided libraries by name
      only would put `tzdata` into the file although nothing that runs requires it.
    - Exception: a provided library that a library of the lock requires with an extra is not pruned,
      because `--prune` would also drop what the extra needs. The lock of `adapters/msgraphsync` requires
      `httpx[http2]`. Such a provided library is left out by its name, and what it requires is carried
      when Sync does not provide it.
- **A lock that records another version of a provided library than Sync provides is accepted.** On
  2026-11-28 five of the ten project locks record such a version (`ipfabricsync`, `msgraphsync`, `nautobot`,
  `netbox`, `slurpitsync`; for example `certifi` 2026.11.20 against 2026.10.19). A rule that requires equal
  versions would refuse them. The registration checks already refuse a file whose carried library does
  not accept the version that Sync provides (`adapter-library-version`, `adapter-library-missing`), and
  the build applies them. One lock was refused that way: `msgraphsync` held `opentelemetry-sdk` 1.45.2,
  which requires `opentelemetry-api==1.45.2`, and Sync provides 1.45.1. The build names both versions and
  the command `uv lock --upgrade-package 'opentelemetry-api==1.45.1'`, which was run for that project.
- **`uv export --locked` reads the lock with the package indexes that the lock names** (`--index` for each).
  Observed with `uv` 0.9.7 and 0.12.9: when the default index of the computer is another address than
  the lock records, for example an internal mirror in `UV_DEFAULT_INDEX`, `uv` does not accept the lock
  and resolves again. With `--index` for each address of the lock, it accepts the lock and reads no
  network. `--no-index` does not work: `uv` then refuses a lock that names an index.
- **The installer reads no configuration file of `uv`** (`--no-config`). With the SHA-256 values of the
  lock, an index setting cannot change what is installed; a setting such as `no-binary` in
  `[tool.uv.pip]` could still change how. `installer-arguments` and the environment variables of `uv`
  (`UV_DEFAULT_INDEX`, `UV_FIND_LINKS`, `UV_NO_INDEX`) reach the installer: observed with both `uv`
  versions and an empty cache.
    - A build with no network was run for `adapters/netbox` with both `uv` versions: `UV_NO_INDEX=1`,
      `UV_FIND_LINKS` with a directory of seven wheels (`pynetbox` 7.9.0, `hatchling` 1.33.0 and what it
      requires) and an empty cache. The file has the same SHA-256 as the file built from PyPI.
- **The export runs before `uv build`.** A lock that does not agree with the project is refused before
  the build backend of the project runs, and that refusal needs no build backend and no network.
- **The key `pinned-wheels` is removed.** It stated one wheel by its address and SHA-256, for
  `urllib3-future` in `adapters/ipfabricsync`. The lock of that project already records the wheel
  `2.25.907+isolation` with its SHA-256. The lock does not tell the installer where the wheel is, and
  PyPI does not hold that version, so the project states the index in `installer-arguments`
  (`--extra-index-url`). That index cannot give the build another file: the installer refuses a wheel
  whose SHA-256 the lock does not record.
- **A lock written from a plain directory of wheels (`--find-links`) records no SHA-256,** and the build
  refuses it. A lock written from a package index in a directory, whose pages state `#sha256=`, records
  one. The unit tests write such an index and lock their projects with `uv lock --offline`.
- **`uv build` still builds the wheel of the project**, with the build backend that the project pins. A
  later specification, where a deployment builds an adapter file from a source archive or a Git
  reference, may assemble the distribution of the project without running a build backend, so that the
  deployment runs no code of the project at build time. Not decided.
- **Changes after a review of the lock-based build, 2026-11-29.** A reviewer built crafted projects and
  locks against the build. What changed, and what was observed with `uv` 0.9.7 and 0.12.9:
    - **`uv` does not compare a wheel from its cache with a SHA-256 again.** The build ran the build
      backends before the installation, with the cache of the user. A test with a build backend that
      changes a cached library showed the changed file in the second build of the project. The build
      now installs the libraries of the lock first, with a new cache in its temporary directory, reads
      them into memory, and only then runs `uv build`. The wheel of the project and of each local
      project is installed by a second run into another directory, with no package index.
    - **`uv export --locked` reads every source of a lock before it refuses the lock.** It can run the
      build backend of a directory that the lock names, and it sends requests to the indexes of the
      lock when it chooses versions again. The build now reads the lock first and refuses every source
      that is not a package index, the project, a stated local project or Sync, and runs the export
      with `--offline`. A lock that agrees exports with no network and an empty cache for the ten
      projects.
    - **What the export still can run:** the build backend of a local project, or of the directory that
      the lock names for `infrahub-sync`, when the `pyproject.toml` there does not state its version and
      its requirements. The project itself is not built at this step, also with a dynamic version.
    - **With `--offline`, a lock that does not agree gives one of two texts:** "needs to be updated" when
      the cache of `uv` holds every library, "No solution found when resolving dependencies" when it
      does not. The build names `uv lock` for both, and for no other failure of the export.
    - **`uv` accepts a lock whose record of the project names one more library than `pyproject.toml`
      states,** and the export had `--no-dev` only, so a group of `[tool.uv] default-groups` reached the
      file. The export now has `--no-default-groups`, and the build follows the `Requires-Dist` of the
      carried wheels from the project and refuses a library that no requirement leads to.
    - **`uv` 0.9.7 installs a library whose only hash is an MD5.** The build passes only the SHA-256
      options, and writes each line for the installer again from its parts. It evaluates the markers
      itself, with the marker environment of the registration checks, so the build and the checks read
      a marker the same way.
    - **A symbolic link in a project whose target is outside it** ended in the adapter file with the
      content of the target. The build refuses such a project, apart from the links of a virtual
      environment below it.
    - **Sync with an extra.** The export always left out `infrahub-sync`. It now follows Sync as it
      follows every other provided library that is required with an extra.
    - **The Python version for markers stays `3.13.0`.** The repository does not record the full
      version of the image (`contracts/adapter-file.md`).
    - The twenty files of the ten projects keep their SHA-256 through these changes.
    - Not changed, for the later specification: see "Inputs for specification 2" in `handoff.md`.
- **Acceptance check, 2026-11-28.** The ten projects were built for `linux_x86_64` and `linux_aarch64`
  before and after the change. 18 of the 20 files have the same SHA-256. The two `msgraphsync` files
  differ in seven libraries `microsoft-kiota-*`: 1.19.0 before (the newest on the index that day), 1.18.0
  after (the lock). `uv` 0.9.7 and 0.12.9 give the same bytes for the ten `linux_aarch64` files.

## R18. `configs convert`

**Decision**: `configs convert` reads the declaration of the named adapter from the Sync API by default,
and from a file with `--adapter-file`. The v2 tables that it owns (`V2_ENVIRONMENT_FIRST`,
`conversion.py:82-124`) stay in the conversion module: they describe v2 configurations, not the adapters.

**Rationale**: the command already calls the Sync API for the live schema of the destination
(`conversion_live_schema.py`), so the API is its normal source. The file option keeps it usable on a
computer that cannot reach the API.

## R19. Tests

**Decision**:

- The unit tests of each adapter move to `adapters/<name>/tests/` and run in a CI job for each adapter,
  with that adapter's lock.
- Core tests that use the NetBox adapter as an example (`tests/plan/`, `tests/runtime_schema/`,
  `tests/compose/`) use a small test adapter that is built as a real adapter file in a fixture. The fake
  installed distribution of `tests/runtime_schema/installed_distribution.py` is replaced by it.
- Parity (FR-012): before the table is removed, a test records the findings of validation for a set of
  packages from the table, and the same set must give the same findings from the declarations.
- SC-002: a plan fingerprint (ADR 0007) from recorded data. Recorded source data exists for `webex`
  (`tests/fixtures/webex/`) and as generic records (`tests/data/second_plan/`). For the other adapters the
  comparison uses the fakes of their unit tests. NetBox also has the nightly run against a real service.
- `tests/configuration/test_contracts.py:1744` (the frozen set of nine) and
  `test_adapter_setting_conformance.py` (which reads adapter sources) are rewritten to read the
  declarations and the adapter projects.

## R20. Releasing one adapter

**Changed on 2026-11-30 (decision F).** No release signs a file. What the release of one adapter produces is an
open question of spec.md. The text below records the earlier design.

**Decision**: a tag `adapter-<name>/<version>` and a workflow that builds the file for each platform, signs
each, and publishes them as assets of a GitHub Release. Each adapter project has its own towncrier
configuration and changelog. A pull request that changes one adapter carries a fragment in that project.

**Not decided here**: releases are prepared from `main` only today
(`.github/workflows/trigger-push-stable.yml:55-63`), and `feature/v3-develop` has no release workflow. The
adapter release workflow is written for the branch that releases 3.0; which branch that is belongs to the
3.0 release work, not to this specification.

## R21. Governance

**Added on 2026-11-30.** Principle VI of the constitution must be amended before a stored credential is
released to a build job (FR-049a, R25). The record on the signature is not written (decision F). Two records
are added: 0062 (one active version, which supersedes 0060) and 0063 (the build in the worker).

**Decision**:

- Constitution principle III is amended. A principle is redefined, so the version goes from 1.4.0 to
  2.0.0 under its own versioning rule. `.specify/memory/constitution.md` is a link to
  `docs/docs/development/constitution.md`, so one file changes.
- New decision records: the adapter file and its declaration; "only registered code runs" in place of
  "only installed code runs"; the signature and the setting for files without it; a configuration uses
  one adapter version, and a move changes it.

## R22. What is not decided here

**On 2026-11-30**: the owner of the signing key is no longer a question (decision F). The open questions of the
model of 2026-11-30 are in spec.md and in R25.

- The web interface. The API is described by its OpenAPI document and the generated types follow. A page
  for adapters is not part of this plan.
- The owner of the signing key.
- The proposed [Helm chart (PR 129)](https://github.com/opsmill/infrahub-helm/pull/129) at
  `9ec3b72de63945070add2a5555ebd901f9266a55` declares three scratch volumes with
  `emptyDir.medium: Memory` and no `sizeLimit`. The diff does not define a separate adapter unpack
  mount. Whether a pod on a supported cluster can load a compiled library still needs a runtime
  check and confirmation from the chart owners (T099).

## R23. Result of the spike

Tasks T001 to T005. Every result below was observed on 2026-11-25 unless it is marked "not verified". The
scripts and the files were written outside the repository and are not kept.

**Summary**:

- An IP Fabric adapter file passes the three checks of R3 when `urllib3-future` is installed without the
  module `urllib3`. Three ways to do that were tried and all three work. SC-002 and FR-001 are not amended.
- The Slurp'it file passes every check.
- The Microsoft Graph file fails check 3 as R3 words it, because two carried libraries install under the
  namespace `opentelemetry`, which the provided library `opentelemetry-api` also uses. The file imports
  correctly. The rule must be refined before the checks are written (R3, "Namespace packages").
- In the Compose stack a compiled library does not load from `/tmp/infrahub-sync`. The mount is `noexec`.
  The IP Fabric adapter cannot be imported there. With `exec` added to the options of that one mount, it
  imports. This needs a decision that this section does not take.
- No file exceeds a default limit of R5. The defaults are not changed. The Microsoft Graph file uses 88%
  of the member limit.

### How the files were built (T001, T003)

- **Provided libraries.** 123 distributions, installed for Linux and CPython 3.13 from the lock into a
  directory outside the repository, once for `x86_64` and once for `aarch64`. The list of names and
  versions is the same as the one that `importlib.metadata.distributions()` returns in the image, apart
  from `infrahub-sync` itself.

    ```bash
    uv export --frozen --extra service --no-dev --no-emit-project --no-hashes -o service-requirements.txt
    uv pip install --target provided/site-x86_64 --python-version 3.13 \
      --python-platform x86_64-manylinux_2_28 --only-binary :all: --no-deps -r service-requirements.txt
    ```

- **One file.** The vendor client is installed into an empty directory, with the provided versions given
  as constraints, so that a requirement that the provided libraries cannot meet stops the installer.

    ```bash
    uv pip install --target tree --python-version 3.13 --python-platform x86_64-manylinux_2_28 \
      --only-binary :all: --constraint provided-versions.txt "ipfabric>=8.0,<9"
    ```

    The same command with `aarch64-manylinux_2_28` builds the file for `linux_aarch64`. The requirements
    were `ipfabric>=8.0,<9`, `slurpit-sdk>=0.9.52,<0.10`, and `msgraph-sdk azure-identity` (the two names
    that `docs/docs/release-notes/infrahub-sync/release-2_1_0.mdx:55` gives; no extra of `pyproject.toml`
    names them).
- **Then**, for each distribution in the directory whose name is a provided library, every file of its
  `RECORD` is deleted. The directory `bin/` and the file `.lock`, which the installer writes, are left out.
  The adapter module is copied to `infrahub_sync_<name>/adapter.py`, not to
  `infrahub_sync/adapters/<name>.py` as T001 says, because a member under `infrahub_sync/` fails check 3
  by definition (R1 names the package `infrahub_sync_netbox/`). A declaration with six fields is added. The
  members are written in sorted order with a fixed timestamp, compressed with deflate.
- **What the installer resolved**: `ipfabric` 8.2.0 with `niquests` 3.21.3 and `urllib3-future` 2.25.907;
  `slurpit-sdk` 0.9.158; `msgraph-sdk` 1.65.0 with `azure-identity` 1.27.0.

### Checks of R3 on each file (T002, T003)

The checks were applied by a script that reads the `METADATA`, `WHEEL` and `RECORD` members of the zip
archive and the `RECORD` files of the provided libraries, with Python 3.13. Requirement markers were
evaluated for CPython 3.13 on Linux. The results are the same for the `x86_64` and the `aarch64` files.

| Check | `ipfabricsync`, as the installer writes it | `ipfabricsync`, without the module `urllib3` | `slurpitsync` | `msgraphsync` |
| --- | --- | --- | --- | --- |
| 1. Carried library that Sync provides, after the removal | none | none | none | none |
| Provided libraries that the installer had added, and that were removed | 14 | 14 | 8 | 18 |
| 2. Requirement that a provided version does not meet | none | none | none | none |
| 2. Requirement that is neither provided nor carried | none | none | none | none |
| 3. Top-level module name that collides | `urllib3`, carried by `urllib3-future` | none | none | `opentelemetry`, carried by `opentelemetry-sdk` and `opentelemetry-semantic-conventions` |
| `.pth` file, `sitecustomize.py`, `usercustomize.py` | `urllib3_future.pth` | none | none | none |
| Member that no `RECORD` lists | none | none | none | none |
| Entry point in the group `infrahub_sync.adapters` | none | none | none | none |
| Carried libraries | 12 | 12 | 2 | 24 |
| Carried libraries with compiled code | `cachebox`, `jh2`, `qh3` | `cachebox`, `jh2`, `qh3` | none | `aiohttp`, `frozenlist`, `multidict`, `propcache`, `yarl` |
| Result | refused: check 3 and the `.pth` rule | passes | passes | refused: check 3 |

More facts from the same check:

- **Console scripts.** The installer wrote scripts into `bin/` for `ipfabric` (eight `ipf_*` scripts),
  `deepdiff` (`deep`) and `python-toon` (`toon`). They were left out of the files. The `RECORD` of each
  library lists them, so the build command must leave them out on purpose.
- **Namespaces.** `msgraphsync` carries two namespace directories. `azure/` (`azure-core`,
  `azure-identity`) is used by no provided library. `opentelemetry/` is used by the provided
  `opentelemetry-api`. The carried libraries add `opentelemetry/sdk` and `opentelemetry/semconv`; the
  provided library holds `_logs`, `attributes`, `baggage`, `context`, `environment_variables`, `metrics`,
  `propagate`, `propagators`, `trace`, `util` and `version`. No name below `opentelemetry/` is in both.
  `microsoft-kiota-abstractions` requires `opentelemetry-sdk>=1.27.0`, so the adapter needs it.
- **`.pth` files.** One carried library ships one: `urllib3-future`, in its wheel on PyPI. No carried
  library of `slurpitsync` or `msgraphsync` ships one.
- **Platform.** Every compiled library has a wheel for `aarch64`: the installation with
  `--only-binary :all:` succeeded for `aarch64-manylinux_2_28` for the three adapters. The Slurp'it file
  holds pure Python only (`py3`, `any`).
- **Interpreter tags (R4).** The three compiled libraries of `ipfabricsync` do not share one interpreter
  tag: `cachebox` states `cp313-cp313`, `jh2` states `cp311-abi3` and `qh3` states `cp37-abi3`. R4 and
  `contracts/adapter-file.md` derive `python_tag` from "the one interpreter tag that the compiled libraries
  share". That wording has no answer for this file and must be refined. Whether the comparison with
  `packaging.tags.sys_tags()` that R4 also states accepts all three was not verified.

### `urllib3-future` without the module name `urllib3` (T002)

The wheel of `urllib3-future` 2.25.907 on PyPI installs three things: the package `urllib3_future/` (126
files), a second copy under `urllib3/` (126 files), and `urllib3_future.pth`. The `.pth` file holds code
for the interpreter start that replaces `urllib3/` in `site-packages` with the content of
`urllib3_future/` (read from the file; it was not run). The README of the project, read from the
`METADATA` of the wheel, documents two ways to install it without `urllib3/` and without the `.pth` file.
Both were done, and a third.

| Way | Command, added to the installation above | Observed result |
| --- | --- | --- |
| The prebuilt wheel `2.25.907+isolation` from the index of the project | `--extra-index-url https://jawah.github.io/urllib3.future/isolation/simple/ --index-strategy unsafe-best-match` | Installed `urllib3-future==2.25.907+isolation`, tag `py3-none-any`. No `urllib3/`, no `.pth` file. The file passes every check. |
| A build from the source distribution | `--no-binary urllib3-future`, with `URLLIB3_NO_OVERRIDE=1` in the environment | Built a wheel with the tag `py3-none-any`. No `urllib3/`, no `.pth` file. The file passes every check. It breaks the rule "binary distributions only" of T001 for this one library. |
| Deleting `urllib3/` and `urllib3_future.pth` after the installation of the PyPI wheel | none | The file passes every check. The `RECORD` of `urllib3-future` then lists files that the archive does not hold. |

- **What the build uses since 2026-11-28.** The first way, with the version and the SHA-256 of the lock
  (R17). The history of the project `adapters/ipfabricsync/`:
    - First it stated `--extra-index-url` with `--index-strategy unsafe-best-match` in
      `installer-arguments`. The installer then chose versions, so every requirement of the build could
      come from the index of the project.
    - On 2026-11-27 it stated the one wheel in a key `pinned-wheels`, by its address and SHA-256.
    - Since 2026-11-28 the build installs what `adapters/ipfabricsync/uv.lock` records:
      `urllib3-future` `2.25.907+isolation` with the SHA-256 of that wheel. The key `pinned-wheels` is
      removed. The project states `--extra-index-url` with the index of `urllib3-future` again, and no
      index strategy, because PyPI does not hold the version `+isolation`. The index cannot give the
      build another file, for this library or any other.
    - Observed on 2026-11-28 with `uv` 0.9.7 (the release of the image) and 0.12.9: without that index
      the installer finds no `urllib3-future==2.25.907+isolation` and the build is refused; with it, the
      files built for `linux_x86_64` and `linux_aarch64` have the same SHA-256 as the files that the
      build with `pinned-wheels` gave on the same day, and carry
      `urllib3_future-2.25.907+isolation.dist-info` and the module
      `urllib3_future`, no module `urllib3` and no `.pth` file.
    - A new release of `urllib3-future` reaches the file only when the lock of the project records it.
- The README says that the `+isolation` wheel comes "with a verifiable attestation". Not verified.
- Whether the project publishes an `+isolation` wheel for every release is not known. The README uses
  `2.25.900+isolation` in its example.
- **Does `ipfabric` then import?** Yes, in the three ways, when the scratch mount allows compiled code (see
  "Compiled libraries in the scratch space of the Compose stack"). In the image, with the unpacked
  directory appended to the import path:
    - `import ipfabric` and `from ipfabric import IPFClient` succeed, and `niquests`, `urllib3_future`,
      `cachebox`, `jh2` and `qh3` load from the unpacked directory
    - `urllib3` is version 2.8.0 from `/opt/infrahub-sync/venv`, before and after
    - `niquests.get()` to an HTTP server in the same process returns 200, and its response object comes
      from `urllib3_future.response`
    - `requests.get()` to the same server returns 200, and its response object comes from
      `urllib3.response`; `pynetbox` and `pynautobot` were imported in the same process
    - `IPFClient(base_url=<that server>, auth=..., verify=False)` raises `KeyError: 'apiVersion'`. The
      test server does not answer as IP Fabric does. A plan from recorded IP Fabric data (SC-002) was not
      tried.
- The file with the PyPI wheel as installed gives the same results in the image, because the directory is
  appended: the `urllib3` of the image is found first and Python does not process the `.pth` file. It is
  still refused by check 3 and by the `.pth` rule.

### Measurements in the image (T004)

**Which image.** Not the image of the repository `Dockerfile` as it is, and not `python:3.13-slim-bookworm`
alone. The `Dockerfile` of this branch at `50aa65ae` was built with its `web` stage and the line
`COPY --from=web` removed, because the submodule `frontend/vendor/infrahub` is not checked out in this
worktree and the `web` stage stops without it. The base image, the `build` stage, the virtual environment,
the user 10001 and the directories are those of the `Dockerfile`. It was built for `linux/arm64`, the
processor of the host (macOS on Apple silicon, Docker server 29.8.2), and measured with the `aarch64`
files, so that no processor emulation changes the times.

```bash
docker build --platform linux/arm64 -f Dockerfile.no-web -t spike-031-sync:arm64 .
docker run --rm --platform linux/arm64 --read-only --network none \
  --tmpfs /var/lib/infrahub-sync:uid=10001,gid=10001,mode=0700 \
  --tmpfs /var/lib/infrahub-sync/prefect:uid=10001,gid=10001,mode=0700 \
  --tmpfs /tmp/infrahub-sync:uid=10001,gid=10001,mode=0700 \
  -v <files>:/spike/files:ro -v <scripts>:/spike/scripts:ro \
  spike-031-sync:arm64 python /spike/scripts/measure.py <adapter> /spike/files/<file>
```

The three `--tmpfs` values are the strings of `x-sync-scratch` (`docker-compose.yml:34-37`), and
`--read-only` is the `read_only: true` of the `sync-worker` service. The image sets the user 10001.

The script, in one process:

1. imports `infrahub_sync.service.app`, `infrahub_sync.service.flow`, `pynetbox`, `pynautobot` and
   `requests` (2,034 modules loaded)
2. copies the file to `/var/lib/infrahub-sync/adapters/`, the place of the cache in R10
3. reads `VmRSS` from `/proc/self/status` and the used space of both mounts with `os.statvfs`
4. computes the SHA-256 of the file with `hashlib` and unpacks it with `zipfile.ZipFile.extractall` into
   `/tmp/infrahub-sync/stage/adapter`, each timed with `time.perf_counter`
5. appends that directory to `sys.path`, imports `infrahub_sync_<name>.adapter` and the modules of the
   vendor client, and reads the same values again

Each value in the table is from one run. The times to hash and unpack were measured in three runs for
each file and differ by at most 0.13 seconds. The memory values of `slurpitsync` and `msgraphsync` were
measured in three runs and differ by less than 1 MiB. The import time and the memory values of
`ipfabricsync` were measured once for each of its four files, and the four differ by less than 100 KiB.

| Measurement | `ipfabricsync` (`+isolation` wheel) | `slurpitsync` | `msgraphsync` |
| --- | --- | --- | --- |
| Size of the file, `linux_x86_64` | 4,792,922 bytes (4.6 MiB) | 88,206 bytes | 33,395,103 bytes (31.8 MiB) |
| Size of the file, `linux_aarch64` | 4,505,951 bytes (4.3 MiB) | 88,206 bytes | 33,357,199 bytes (31.8 MiB) |
| Members | 532 | 66 | 17,556 |
| Unpacked size, `linux_x86_64` | 15,074,747 bytes (14.4 MiB) | 361,845 bytes | 147,405,582 bytes (140.6 MiB) |
| Unpacked size, `linux_aarch64` | 13,564,586 bytes (12.9 MiB) | 361,845 bytes | 148,592,307 bytes (141.7 MiB) |
| Time to hash | 0.002 s | less than 0.001 s | 0.017 s |
| Time to unpack | 0.04 s | 0.003 s | 0.57 s to 0.69 s in three runs |
| Time to import | 0.39 s | 0.02 s | 0.23 s |
| Resident memory before | 202,604 KiB | 202,596 KiB | 202,600 KiB |
| Resident memory after unpacking | 203,132 KiB | 203,108 KiB | 216,760 KiB |
| Resident memory after the import | 236,792 KiB (33 MiB more) | 204,212 KiB (2 MiB more) | 230,508 KiB (27 MiB more) |
| Highest resident memory | 236,792 KiB | 204,212 KiB | 235,144 KiB |
| Space used in `/tmp/infrahub-sync` after unpacking | 14,380 KiB | 488 KiB | 184,508 KiB (180 MiB) |
| The same after the import | 19,372 KiB, 279 `.pyc` files written | 972 KiB, 50 `.pyc` files | 188,052 KiB, 327 `.pyc` files |
| Space used by the file in the cache directory | 4,404 KiB | 88 KiB | 32,576 KiB |
| Adapter module imports with the mounts of `docker-compose.yml` | no | yes | yes |
| Adapter module imports with `exec` added to `/tmp/infrahub-sync` | yes | yes | yes |

- The import and memory values of `ipfabricsync` and of `msgraphsync` are from the run with `exec` added;
  the import of `ipfabricsync` fails without it. The sizes, the member counts and the times to hash and
  unpack do not depend on the option.
- The files of the other two ways for `ipfabricsync` have 532 and 533 members and sizes within 600 bytes.
  The file with the PyPI wheel as installed has 659 members and 4,941,465 bytes (`aarch64`).
- The files in a memory-backed mount are not part of the resident memory of the process. The memory that
  one Microsoft Graph run holds is the 27 MiB of the process plus 184 MiB of unpacked files, and the
  worker holds 32 MiB for the cached archive. The unpacked files use 180 MiB for 141.7 MiB of content,
  because each of the 17,556 files uses whole blocks of 4 KiB.
- The import writes `.pyc` files into the unpacked directory.
- `msgraph/` alone is 16,744 members and 130 MB of the Microsoft Graph file.
- Hashing and unpacking the largest file took 0.58 s to 0.71 s in the three runs (SC-008 expects less
  than one second).

### Compiled libraries in the scratch space of the Compose stack (T004)

- **Observed mount options.** `/proc/mounts` in the container shows
  `tmpfs /tmp/infrahub-sync tmpfs rw,nosuid,nodev,noexec,relatime,mode=700,uid=10001,gid=10001`. A
  Compose file with the three strings of `x-sync-scratch` and `read_only: true`, run with
  `docker compose run`, shows the same options for the three mounts. The option strings of
  `docker-compose.yml` do not name `noexec`; the mount has it.
- **Result with these options.** No compiled module loads from `/tmp/infrahub-sync`. The error is
  `ImportError: /tmp/infrahub-sync/stage/adapter/cachebox/_core.cpython-313-aarch64-linux-gnu.so: failed
  to map segment from shared object`.
    - `ipfabricsync`: the adapter module does not import. `deepdiff`, a requirement of `ipfabric`, imports
      `cachebox`, and `import cachebox` fails. `import qh3` fails the same way.
    - `msgraphsync`: the adapter module imports, and `aiohttp`, `frozenlist`, `multidict`, `propcache` and
      `yarl` import. Each of their eight extension modules fails when it is imported directly, and
      `/proc/self/maps` shows no executable mapping from the directory. Which code these libraries then
      use was not examined.
    - `slurpitsync`: no compiled code; the adapter module imports.
- **Result with `exec`.** With `--tmpfs /tmp/infrahub-sync:uid=10001,gid=10001,mode=0700,exec` the mount
  shows `rw,nosuid,nodev,relatime`, the three extension modules of `ipfabricsync` and the eight of
  `msgraphsync` load from the directory, and both adapter modules import.
- **`linux_x86_64`.** The `x86_64` files were loaded in a container of `python:3.13-slim-bookworm` for
  `linux/amd64` (Python 3.13.18, processor emulation), not in the image: the provided libraries and
  `infrahub_sync` were mounted read-only on the import path. The results are the same: with `noexec` the
  IP Fabric adapter module does not import and no extension module loads; with `exec` every extension
  module loads and both adapter modules import.
- **Kubernetes.** Whether the memory-backed volumes of the Helm chart are mounted `noexec` was not
  verified. The chart is in another repository (R22).

### Decision (T005)

- **IP Fabric.** The file can pass the module collision check. SC-002 and FR-001 stay as they are for
  `ipfabricsync`. The build of that adapter must install `urllib3-future` without the module `urllib3`.
  Recommendation of this spike, not a decision: use the `+isolation` wheel, because it keeps the rule
  "binary distributions only" and the `RECORD` matches the archive; the cost is a second package index in
  the build of one adapter.
- **Limits of R5.** No file exceeds a default. The largest file uses 31.8 MiB of 64 MiB, 141.7 MiB of
  256 MiB, and 17,556 of 20,000 members. The defaults of R5 and of `contracts/adapter-file.md` are not
  changed. The member limit leaves room for 2,444 more members in the Microsoft Graph file.

Three points are open after the spike. None is a condition of T005, and each changes a later task:

1. **The scratch mount refuses compiled code.** Without a change, `ipfabricsync` cannot run in the Compose
   stack, and `msgraphsync` imports without the compiled modules of its HTTP libraries; a run of
   `msgraphsync` was not tried. The two ways that were seen: add `exec` to the options of
   `/tmp/infrahub-sync` in `docker-compose.yml` (tried, works), or unpack an adapter file somewhere else
   (not tried). The container is read-only and its three writable mounts are all `noexec`, the cache
   directory of R10 included, so another place also needs a change of the deployment. The first way
   removes a protection of the scratch space for every Sync service that uses `x-sync-scratch`, unless
   the worker gets its own list. This is a security decision for the product owner, and it comes before
   any later task that expects a compiled library to load.
2. **The namespace rule of check 3.** As R3 words it, `msgraphsync` is refused in format 1. A rule that
   would accept this file: when a top-level directory is a namespace in the file and in the provided
   library (no `__init__.py` on either side), compare the names one level below. The names one level
   below were compared by hand for this file; the rule was not written or tested as code.
3. **The wording of `python_tag` in R4**, for a file whose compiled libraries state different interpreter
   tags.

## R24. A verified unpacked copy of each adapter file on the worker (T109)

*Superseded on 2026-12-07 by R28 and R30.*

Established on 2026-11-26 from the code of this branch, `Dockerfile`, `docker-compose.yml` and Prefect
3.8.6. T106 measured the unpack at about 85% of the load time of `msgraphsync` (0.974 s of 1.15 s,
`quickstart-results.md`, section L).

### Where adapter code runs, and as which user

- The worker container runs `python -m infrahub_sync.service.worker`, a Prefect process worker
  (`infrahub_sync/service/worker.py`, `ServiceProcessWorker(ProcessWorker)`). For each flow run it starts
  one child process (`prefect/workers/process.py`, "Execute flow runs as subprocesses"). The child runs
  the stage: `_worker_execution_context` calls `load_registered_adapter`, which unpacks the file, and then
  the stage imports and runs the adapter code. The process that unpacks the file is the process that
  runs adapter code.
- The image sets `USER 10001:10001` (`Dockerfile`). The `sync-worker` service of `docker-compose.yml` sets
  no `user`, so the worker and every child run as uid 10001. The child inherits the user of the worker.
- The four writable mounts of the worker, the unpack directory `/var/lib/infrahub-sync-unpack` included,
  are owned by uid 10001 with mode 0700.
- The child holds `INFRAHUB_SYNC_DATABASE_URL` and the object store keys in its environment
  (`x-sync-storage`). The trust root of a run is the row of the adapter version in the database, which
  the child can reach; this is the same for the archive cache of R10.

### Whether the copy can be made unwritable to the run process

- **Mode 0555 for directories and 0444 for files, same owner.** Does not hold. The owner of a file can
  change its mode with `chmod` without any privilege, so adapter code can make the copy writable again.
  The mode stops an accidental write only, for example the byte code that Python writes next to a
  module that it imports.
- **Another owner.** Does not hold. uid 10001 has no capability (`CAP_CHOWN`, `CAP_SETUID`), so the
  worker cannot give the copy to another user and cannot start the child as another user.
- **A read-only bind mount.** Does not hold. Compose fixes mounts when the container starts, and the
  copies are made later, when a run first uses a file. A mount at run time needs `CAP_SYS_ADMIN`.
- **A second user for the run process.** Does not hold in the current deployments. The worker would have
  to run as root, or with `CAP_SETUID`, and do the unpack itself before it starts the child as another
  user. That changes the non-root posture of the image and moves the unpack out of the child.
- **Kubernetes.** The same limits apply to one container. One mechanism would hold there: a second
  container of the pod that unpacks files into a volume that the worker container mounts with
  `readOnly: true`. It is a new component with its own protocol, and Compose has no equivalent with one
  user. Not chosen; it is an option for later.

**Decision**: no mechanism holds within one uid. T109 implements the fallback of the product owner:
verify the unpacked copy before each run that uses it.

### What the verification compares the copy with

A manifest that the run writes on the worker when it unpacks would be as writable as the copy, so adapter
code could change both. The expected values are therefore read again for each run from the archive whose
size and SHA-256 that run has just verified against the row of the adapter version:

- the list of files and directories, and the size and CRC-32 of each file, from the central directory
  of the archive;
- the SHA-256 of each file, from the `RECORD` of its `*.dist-info` directory when that line names a
  SHA-256, and otherwise by decompressing the member.

A file of the copy must match the SHA-256 of `RECORD` and also the size and the CRC-32 of the member.
The size and the CRC-32 do not bind the content: the author of the file writes both the member and
`RECORD`, and can append four bytes to any content to give it the CRC-32 of the member at the same size.
A `RECORD` line that states the SHA-256 of such other content would let the first run, which imports the
copy that it made, rewrite the copy to that content, and every later run would verify it. Two checks
close this:

- Registration and the build command refuse a file with a `RECORD` line whose SHA-256 differs from its
  member (`adapter-file-record-mismatch`), so the SHA-256 that a worker takes from `RECORD` is the
  SHA-256 of the member.
- A run that makes a copy verifies it against the same values before it renames the copy into place, and
  refuses the run with `adapter-file-unreadable` when the copy differs. This covers a file registered
  before the first check existed.

The verification also refuses a symbolic link, a file or directory that the archive does not hold, a
missing one, and a mode other than 0444 for a file and 0555 for a directory.

### What stays as it is

- A run of the same worker that runs at the same time can write to the copy between the verification
  and the import of another run. The private directory of R10 has the same exposure: it is owned by the
  same uid.
- The copy is kept only when `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` is set. Without it, the file is unpacked
  into the scratch directory of the stage and removed with it, as before.
- When a run cannot use the copy, it unpacks the file into a private directory
  `infrahub-sync-adapter-<token>` directly below `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`. That directory
  outlives a stage that is stopped, so the run holds an exclusive lock on `.infrahub-sync-adapter-<token>.lock`,
  taken before the directory exists, until its stage ends. Each run with the setting removes a private
  directory whose lock no process holds, as the copies remove what a stopped process left.

### Local measurements (T109)

Measured on 2026-11-26 with the `msgraphsync` file built on this computer
(`uv run infrahub-sync adapters build adapters/msgraphsync`, `linux_aarch64`, 31.7 MiB, 17,513 files,
148.6 MB unpacked). The script called the unpack step of `loading.py` (`_unpacked`) with and without
`INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`; nothing was imported, because the file is built for Linux. Medians:

| Where | Unpack for the stage (before T109) | First copy | Verify and reuse | Of which: expected values from the archive | Of which: compare the copy |
| --- | --- | --- | --- | --- | --- |
| Linux container, `tmpfs` with `exec`, uid 10001, 7 rounds | 0.714 s (0.626 to 1.359) | 0.924 s | 0.356 s | 0.161 s | 0.205 s |
| macOS, APFS, 5 rounds | 2.277 s | 3.496 s | 0.922 s | 0.181 s | 0.738 s |

The Linux container was a throw-away container of the local image `infrahub-sync:dev`, with the code of
this branch on its import path; no stack was running in it.

- The verification takes half the time of the unpack on `tmpfs` (0.356 s against 0.714 s), and 40% on
  macOS. On the release Compose file, T106 measured the unpack at 0.974 s.
- Expected later run, from the four numbers of T106 with the unpack replaced by the verification measured
  here: read 0.004 s, hash 0.010 s, verify about 0.36 s, import 0.143 s, about 0.52 s in all. Before T109
  it was 1.13 s. SC-008 asks for less than 1 second. This is an estimate: the real stack is not measured.
- The first run after a worker start takes longer than before T109 (0.924 s against 0.714 s), because it
  also reads the expected values and sets the modes. SC-008 allows 5 seconds for the first run.
- After the module split of the copy helpers, a second run of the same script gave 0.388 s for the
  verification against 0.722 s for the unpack.
- **Reuse after a real import.** In the same container, which has Python 3.13 on `aarch64` like the file,
  three new Python processes ran one after the other, as the worker runs each flow run in a child process.
  Each one used the copy, imported the two classes that `entry` names, and released them. Run 1 made the
  copy (unpack 1.082 s, import 0.248 s). Runs 2 and 3 reused it (verify 0.409 s and 0.385 s, import 0.158 s
  and 0.157 s). No `__pycache__` directory was written into the copy, without `PYTHONDONTWRITEBYTECODE`:
  the modes 0444 and 0555 stop the byte code that the import would write.

### What adapter code can still do to the copies

The lock files (`<sha256>.use`, `<sha256>.make`) and the size files (`<sha256>.bytes`) are writable by
adapter code, which runs as the same user. A changed size file changes which copy is removed first; a
process that holds `<sha256>.make` and stops working makes later runs of that file wait for it; a removed
or replaced lock file makes a run fall back to an unpack for its stage. Each of these costs time or
memory, not integrity: what a run imports is still compared with the archive that the run has verified.

## R25. One active version, and a worker builds an adapter from its source (2026-11-30)

The product owner decided on 2026-11-30 the adapter model of [spec.md](./spec.md), session 2026-11-30
(decisions A to K). This section records how the design follows from it, what of the earlier design stays,
and the points that the decisions do not settle. The earlier sections R11 to R15 carry a note that names what
this section replaces.

### What stays from the earlier design

- The adapter file, its declaration and its checks (R1 to R5, [contracts/adapter-file.md](./contracts/adapter-file.md)).
- The loading step of a run (R10), with one change: step 2 reads the active version
  (`adapter_active_versions`) instead of the version of the configuration. Steps 3 to 9 are unchanged, and so is
  the verified unpacked copy (R24).
- The validation rows (`configuration_version_adapters`) and the rule "a run reads its source only when its
  configuration version was validated with the version that it loads" (FR-026, FR-026a).
- The storage of the file (R6) and the rule on removed rows (R7).
- The cause codes of a run, with the changes of [contracts/http-api.md](./contracts/http-api.md), and the rule that
  no adapter refusal counts toward the stop of a schedule (R14, decision 2).
- `adapters build` on the computer of an author and in the build of the image (R17). It still runs `uv` and the
  build backend of the project. Decision C keeps prebuilt files for sites with no network and for adapters with
  compiled code of their own, and those files need it.
- The ten adapter projects, the image stage that builds their files, and the parity tests.

### One active version (decision A)

**Decision**: a new table `adapter_active_versions` holds the active version of each adapter
([data-model.md](./data-model.md)). An install, a rollback and a start change it in one transaction with the
history entry, the validation rows, the warning and the audit event. A run reads it at its start.

**Rationale**:

- A configuration that names an adapter needs no row of its own, so `configuration_adapters`, the move, the
  per-configuration `adapter_version` of a new configuration version and the refusal
  `adapter-version-not-recorded` have no remaining use. A configuration of an alpha release names its adapter in
  its source, so the start rule (decision E) covers it with no action.
- An install validates the same configuration versions that the move validated (R12): the latest of each
  configuration whose source names the adapter, and each one that a schedule that is not deleted names. The
  validation function is the one that R12 defines once. The install no longer waits for every validation to pass:
  it records the validations that pass and warns with the rest (FR-052, FR-053).
- A configuration version that the install found not valid has no validation row with the active version. Its
  run validates it again at start (FR-026a), finds the same error finding, and is refused with
  `adapter-version-not-validated`. So the refusal needs no stored list of failures: the stored warning
  (`adapter_history_findings`) serves the answer, the adapter page and the health check only.
- Each transaction that validates with the active version locks its row, as the earlier design locked the row of
  `configuration_adapters`. The races of R12 ("A race") and of the schedule check keep their answers
  (`409 config-adapter-changed`, `422 schedule-version-not-valid-for-adapter`).
- The removal and the registration of the same file at the same moment could leave a version with no object
  ("Known defects and gaps", number 1, of `handoff.md`). Both now lock the row of `adapter_active_versions` of the
  adapter, which closes it.

### History and kept files (decision B)

**Decision**: two new tables, `adapter_history` and `adapter_history_findings`. The file of a version stays while
its row is `registered`. After each activation, Sync removes the files that FR-058 no longer keeps.

**Rationale**: `adapter_versions` already keeps its row after a removal (R7), so an earlier run and a history entry
keep their name, version and checksum. A rollback reads the stored row and the stored object, and builds nothing
(FR-056); the checks of the loading step (R10, step 3) run on the stored row, so a rollback to a version that cannot
run under this release is refused before it becomes active.

### The source and the build job (decision C)

**Decision**:

- The CLI packs a source archive ([contracts/adapter-file.md](./contracts/adapter-file.md), "The source
  archive") and sends it to `POST /api/adapters/install/source`. The Sync API checks the archive rules, stores the
  archive in the object store, writes the source and the build job, and starts the job. It reads no member as
  code and builds nothing.
- A build job runs in a worker. The proposed way: a flow run of the service deployment, which the Sync API starts
  as it starts a run, with the identifier of the build job as its parameter. The flow reads the job from the
  product database. The entrypoint is the service flow, so the admission rule of the worker (FR-029,
  `_admission_refusal` in `infrahub_sync/service/worker.py`) does not change. To check in the first task of the
  plan: whether the admission rule or the flow parameters allow a second kind of job without a change. The
  alternative is a loop in the worker that takes `waiting` jobs from the table.
- After a build that passes, the worker stores the adapter file and runs the install in the same flow: the checks
  of FR-015, the validation, the activation and the history entry, with the store method that the Sync API uses
  for a prebuilt file. The worker reads and writes the product database directly (R10), so the install of a built
  file needs no request of a client. `adapters install` reads the job until it holds the result.
- A Git source is read by the worker over HTTPS, for each build job. The runtime image holds neither `git` nor
  `uv` (`development/Dockerfile`, stage `runtime`). Two ways remain: add the `git` program to the runtime image,
  or a Git library in Python (a new dependency, which principle VII asks to justify). Not chosen; the plan names
  the choice as the first task of the Git part. A host-specific archive download is not enough: it does not give
  the commit SHA of a tag on every host, and decision C records the commit SHA.

### No code of the project runs during a build (decision D)

**Decision**: the build of a worker is Sync's own code. It reads `pyproject.toml`, `uv.lock` and the declaration as
data, downloads the wheels of the lock from the package index of the deployment, checks each SHA-256, unpacks
each wheel, copies the package of the adapter as files, writes the `*.dist-info` of the adapter itself, and writes
the adapter file ([contracts/adapter-file.md](./contracts/adapter-file.md), "The build").

**Rationale**:

- `uv export --locked` can run a build backend before it refuses a lock (handoff, "Inputs for specification 2").
  The build of a worker therefore does not run `uv`: it reads the lock as TOML (`tomllib`, Python 3.11 and later,
  which the service needs anyway) and walks the requirements of the project itself. The rules for markers, for
  provided libraries and for extras are those of `adapters build` (R17), and the plan shares the code that
  evaluates them.
- A wheel is a zip archive with a fixed layout. Unpacking it runs nothing. A source distribution would need its
  build backend, so a library with no wheel for the target is refused (FR-065).
- The adapter's own package is copied as files. Its `*.dist-info` comes from the static `[project]` table, so a
  project whose `version` or `dependencies` is `dynamic` is refused: only a build backend could compute it. The ten
  maintained projects state both as static values (for example `adapters/webex/pyproject.toml`).
- The build runs no load check, unlike `adapters build` (FR-046): a load check imports the adapter. The first
  import is in a run, through the loading checks of R10 (FR-064).
- `installer-arguments` is refused and `[tool.uv]` is ignored (FR-066). The choice is a part of this revision that
  decision D asked for ("say which"): a project that states `installer-arguments` expects another package index
  than the one of the deployment, so a silent build from another index would surprise its author; `[tool.uv]` and
  `uv.toml` are normal in every `uv` project, for its own development, and the build reads none of their keys.

**The boundary of the build process (FR-067a)**:

- The build process is a child process that the worker starts for one build job, in a process group of its own,
  with an empty environment and a new temporary directory as its working directory. The time limit ends the whole
  process group, which answers the point "A timeout ends `uv` only" of the handoff.
- No code of the project runs in it, so the boundary protects against the parsing of an untrusted archive and
  untrusted wheels by Sync's own code, and against a leak of the worker's settings into that work.
- "Reaches only the package index": the build code sends requests only to the address of the setting and to the
  file addresses that the pages of that index give. The public Python Package Index serves its files from another
  host (`files.pythonhosted.org`) than its pages (`pypi.org`), so the files are on another host than the index in
  the default case. A limit of the network enforced by the system (a proxy, a network namespace or a network
  policy of the deployment) is not part of the Compose deployment today. Whether the decision asks for one is a
  point for the product owner.

### The package index and the credentials (decisions I and J)

**Decision**: the settings of [contracts/cli.md](./contracts/cli.md), "Environment of the deployment". The Sync API
releases the stored credential that the Git reference names, and the one that the package index setting names, to
the worker identity that took the build job, only while the job is `building`, through a new route beside the release route
of runs ([contracts/http-api.md](./contracts/http-api.md), "Worker routes").

**Rationale**: the release route of runs already gives a value only to the `worker` account and only for a run in
progress (record 0057), and it keeps the value out of every log and record. A build job needs the same guarantee.
The Sync API reads the name of the index credential from its own copy of the setting, so a worker cannot ask for
another credential by name.

**Conflict with the constitution**: principle VI says that the Sync API releases a value "only through the worker
route that releases the values of a run in progress". A release to a build job is another route. Principle VI must
be amended (FR-049a) before the first change that releases a credential to a build job.

**Conflict inside decision D and I**: the build process gets an empty environment with no credential (D), and a
mirror needs a credential (I). Two ways: the download of the wheels is a step of the worker outside the build
process, which keeps the credential and leaves the build process with no network; or the build process receives
the credential through a pipe and not its environment. Not decided (spec.md, Open Questions). The same holds for
the Git token, but decision J gives the token "to the worker for that build job", so the read of the repository can
be a step of the worker before the build process starts.

### The start rule (decision E)

**Decision**: [contracts/adapter-file.md](./contracts/adapter-file.md), "The adapter files that a start installs or
adds".

**Rationale and consequences**:

- A start that finds no active version, or an active version that cannot run under this release, activates the
  image's version. This replaces the refusal `adapter-version-not-recorded` and the move of each configuration of
  an alpha deployment (R14).
- It reverses the rule of R14 and of `infrahub_sync/service/bootstrap.py` that bootstrap does not decide which code
  runs. The plan changes the docstring of that module and the text of record 0060, which record 0062 supersedes.
- The rule "a version that has a row in any state is not added again" (R7) covers "a start never adds again a version
  that an administrator removed". It also keeps a start from adding again a version whose file was removed
  automatically.

### The cause codes of decision 3

- `adapter-unpack-dir-error` for a disk error on the unpack directory, outside the repair list.
- `adapter-declaration-unreadable` for a stored declaration that cannot be read, in the repair list.
- The names are choices of this revision; the decision names the causes and not the codes.
- Store, database and internal errors keep no adapter cause code. Their failure record and the run log hold the class
  of the error. The plan checks each place of the loading step that turns such an error into text.

### The points of the handoff, "Inputs for specification 2"

Each point of that section of `handoff.md`, and its answer under decision D:

| Point | Answer |
| --- | --- |
| `installer-arguments` can name any address | Refused in a source build (FR-066). The package index comes from the setting of the deployment (FR-068). `adapters build` keeps the table for an author. |
| The whole environment reaches `uv` and each build backend | The build process has an empty environment, runs no `uv` and no build backend (FR-064, FR-067a). |
| A build backend is code of the project | It never runs in a build of a worker (FR-067). |
| `uv export --locked` can run a build backend | The build of a worker reads the lock as TOML and runs no `uv`. |
| The rule "beside the project" for local projects | Open: a source archive or a Git reference that requires another adapter project (spec.md, Open Questions). |
| A timeout ends `uv` only | The time limit ends the process group of the build (FR-067a). |
| The symbolic link rule leaves out a virtual environment | The source archive holds regular files only, and the CLI packs only the named files ([contracts/adapter-file.md](./contracts/adapter-file.md)). |
| A lock may name a directory as a package index | The build reads no package index of the lock: every wheel comes from the index of the deployment. A library whose source is a directory is refused. |
| The build backend and what it requires are not locked | No build backend runs. |
| A provided library required with an extra | Unchanged: the build takes the word of the lock for its requirements, as `adapters build` does. |
| The Python version for markers is `3.13.0` | Unchanged. |

### Points for the product owner

These points follow from the decisions and are not settled by them. The product owner answered each of them on
2026-11-30 (spec.md, second session); "Changes after the second session" below records what the answers change in
this section.

- The tables that this branch created are in no release. This revision keeps their columns as they are, under the
  rule "no column is added to an existing table" (data-model.md). Whether they may change before the first release,
  which would let `adapter_versions` lose its two signature columns, is not decided.
- `422 config-uses-another-adapter` followed from `configuration_adapters`. Without that table a new configuration
  version may name another adapter than the earlier version. This revision removes the refusal; the product owner
  may want to keep it.
- `adapter-version-not-validated` is repaired by a valid configuration version, or by a rollback; it is not in the
  repair list of decision 2, so the schedule shows `refused_for_adapter` for it, with a hint that names
  `configs version` and `schedules change`.
- The refusal of A is per configuration version: a schedule that names an earlier version that is valid keeps
  running when the latest version is not valid, and a schedule that names a version that is not valid stays refused
  after a valid latest version is registered, until the schedule is changed.
- An install of a version that is known with the same checksum makes it active when it is not (contracts/http-api.md).
- The IP Fabric project names an extra package index for `urllib3-future`. With FR-066 and the default index, its
  source build fails; it is installed from the image or as a prebuilt file.

### Changes after the second session (2026-11-30)

The answers of the product owner change these parts of R25. Where this list and the text above differ, this list
holds.

- **Tables.** The tables of this branch may change before the first release. `configuration_adapters` and the two
  signature columns of `adapter_versions` are dropped ([data-model.md](./data-model.md)).
- **Activation, not rollback.** `adapters activate <name> <version>` makes any kept version active, earlier or newer,
  including a version that a start added. There is no rollback command. History actions are `install`, `activate`
  and `start`.
- **Kept files.** The five versions installed or added most recently are kept, including those that a start added,
  and the active version in addition (at most six files); the oldest is removed first.
- **Adapter sources replace the stored credential of a Git reference.** An adapter source has a name, an HTTPS
  address and an optional token, encrypted with the key of stored credentials. A build request names an adapter
  source, a tag or commit and an optional directory. The token goes only to the address stored with it.
- **The package index is a setting of the Sync API**, changed by an administrator, with an address and an optional
  user name and password, encrypted the same way. The worker settings for the index are not created.
- **The download step is outside the build process.** The worker reads the repository and installs the wheels of
  the lock with `uv` in steps that reach the network; the build process has no network, no credential and an empty
  environment. This answers the conflict between decisions D and I above.
- **Tools of the runtime image.** The image gets `git` and `uv` at fixed versions. No Git library is added. The
  sentence "The build of a worker therefore does not run `uv`" above now reads: it does not run `uv export`, `uv
  build` or `uv lock`; it runs `uv pip install` of wheels with the SHA-256 of the lock, which runs no code.
- **Local path dependencies are refused** when a build request is sent (FR-075). `genericrestapi` returns to the Sync
  package as a provided library, so `webex` and `peeringmanager` no longer require another adapter project. The
  maintained adapters are published to PyPI as `infrahub-sync-<name>`; an author who extends one requires the
  published package and installs the result under its own name.
- **Reserved names.** The names of the adapters that the image carries are reserved; an install under one of them is
  refused (FR-020). This conflicts with an install of a fixed maintained adapter from an adapter source at its
  release tag (User Story 1, FR-047). The third session of 2026-11-30 resolves it: a reserved name is installed
  only from an adapter source whose address is the OpsMill repository, at a release tag, and Sync records the commit
  of the tag. A commit identifier alone is refused, because GitHub serves the commits of forks through the address
  of the parent repository.
- **Constitution.** Principle VI gets a third exception, version 2.2.0, for the access values of adapter sources and
  of the package index setting (FR-049a). Principle III names the Infrahub adapter as the one adapter of the Sync
  package; FR-076 adds `genericrestapi` there (FR-049b), in the same amendment (third session).
- **`--check` on a source** reads the declaration, validates the configurations, runs no build and says that the
  libraries were not checked. For an adapter source, the check runs on a worker as a job whose record is stored,
  marked as a check, and which stores no version, no file and no history entry (third session).
- **A build job of a lost worker** ends `failed` with `adapter-build-worker-lost`, and no other worker takes it.
- **The network.** Only the download step and the read of an adapter source reach the network. Limiting the network
  of the deployment is the job of the operator, and the operator documentation says so (FR-080).

### Changes after the fourth session (2026-11-30)

- **One build path.** The build code of the worker (the download step and the build process,
  [contracts/adapter-file.md](./contracts/adapter-file.md), "The build") is the only build code. Its callers are the
  build job, the image stage, the CI job `adapters` and `infrahub-sync adapters build`. The text of R25 that says
  that `adapters build` keeps running the build backend no longer holds, and neither does the risk of two build paths
  and its parity test.
- **No load check at build time.** The build code imports nothing, so `adapters build` no longer imports the
  adapter. The first import is in a run, through the loading checks of R10. The project tests of each adapter, which
  CI runs, import the adapter in its own environment.
- **No adapter with compiled code of its own in 3.0.** A prebuilt file is only for a site with no network. The
  install refuses a file whose adapter package holds compiled code (`adapter-compiled-code-not-supported`). The
  maintained adapters hold none in their own package; `ipfabricsync` and `msgraphsync` carry compiled libraries,
  which stay accepted.
- **`local-projects` is removed.** No maintained project uses it since `genericrestapi` returned to the Sync
  package.
- **Distribution.** Each adapter release creates a release tag, a PyPI package published by the mechanism that
  publishes `infrahub-sync` from a tag, and a GitHub release at the tag with the prebuilt adapter file attached.
- **Not settled: the package index of the image build and of CI for `ipfabricsync`.** The image stage and CI now
  refuse `installer-arguments` like a build job, and `ipfabricsync` takes `urllib3-future` from another index than
  the public one. spec.md lists this as an open question.

### Changes after the fifth session (2026-11-30)

- **Additional indexes.** The package index setting holds a main index and a list of additional indexes, set by the
  operator, each with its own optional user name and password, encrypted and released under the rules of the amended
  principle VI. The table is `adapter_package_index_extras` ([data-model.md](./data-model.md)). A project still names
  no index.
- **`uv` and several indexes.** The download step does not rely on the order in which `uv` reads indexes
  (corrected after the analysis of 2026-11-30). For each library, the download step uses the index that its `uv.lock` entry names when that address is the main index or an additional index of the setting; otherwise it uses the main index, and when the main index does not hold the locked file, each additional index in its order. It runs `uv` once for
  each index, with only that index. The SHA-256 values of the lock bind every file. So `urllib3-future`
  `2.25.907+isolation`, whose lock entry names the isolation index, comes from that index, and a library whose locked
  version is on the main index comes from the main index even when an additional index holds other versions of it.
- **`ipfabricsync`.** The image stage and CI pass `https://jawah.github.io/urllib3.future/isolation/simple/` as an additional index; its project
  no longer states `installer-arguments`. A deployment runs the version of the image with PyPI alone, and adds the
  index only to build `ipfabricsync` from source. This closes the last open point of the fourth section.

### What the implementation found (2026-12-01)

Tasks T153, T155 and T162 answered the points that this section left to the plan. Where this list and the text
above differ, this list holds. Records 0062 and 0063 ("How the decision is carried out") state the same points.

- **How a worker takes a build job (T155).** The proposed way holds: a flow run of the service deployment with
  `build_job_id` as its one parameter (`infrahub_sync/service/adapter_build_flow.py`). The admission rule of the
  worker reads the deployment, its entrypoint, its pull steps and the job settings of the pool, never the
  parameters of a flow run, so it needs no change, and no loop that takes `waiting` jobs is written.
    - When the orchestrator does not confirm the flow run, the Sync API answers `503 orchestration-unavailable`
      and ends the job `failed` with `adapter-build-not-taken`.
    - Two backstops end a job that no worker will end (`infrahub_sync/product_store/adapter_builds.py`): a
      `waiting` job after three time limits of a build ends with `adapter-build-not-taken`, and a `building` job
      past its deadline and a grace period ends with `adapter-build-worker-lost`. The worker renews the deadline
      when it starts the install.
    - The worker ends the job `built` after the install, with its answer or its refusal, so a `built` job always
      holds a result.
- **The flags of `uv` (T153).** `uv` 0.9.7, the version of the image, has no `uv pip download`. The download step
  runs `uv pip install --target` with `--no-config`, `--no-deps`, `--only-binary :all:`, `--require-hashes` and
  one `--hash` for each wheel that the target can load, `--no-compile-bytecode`, `--python-version` and
  `--python-platform <machine>-manylinux_<major>_<minor>` (`infrahub_sync/adapter_files/worker_download.py`).
    - One run of `uv` for each index, with `--default-index build=<address>`; the user name and the password in
      `UV_INDEX_BUILD_USERNAME` and `UV_INDEX_BUILD_PASSWORD` only.
    - The environment of `uv` holds those values and `SSL_CERT_FILE` (the bundle with
      `INFRAHUB_SYNC_CA_CERTIFICATES`), and nothing else of the worker.
- **How `git` gets the token (T162).** The token is the header `Authorization: Basic` of the user
  `x-access-token`, set as `http.<address>.extraHeader` through `GIT_CONFIG_COUNT` in the environment of each
  `git` process; never on a command line, in the address or in a file
  (`infrahub_sync/adapter_files/git_source.py`). The askpass program that T162 named as the other way is not used.
    - `GIT_TERMINAL_PROMPT=0`, the `https` protocol only, no redirect, no hook, no submodule, no configuration
      or credential helper of the worker; `GIT_SSL_CAINFO` names the bundle of `INFRAHUB_SYNC_CA_CERTIFICATES`.
    - `git ls-remote --exit-code` asks the repository whether a reference is a tag. A reference of 40
      hexadecimal characters is a commit; any other reference must be a tag, never a branch; a tag name with `@`
      is refused. Sync records the commit that the tag resolves to.
- **The boundary of the build process (T154).** It holds by construction: an empty environment, `python -I -B`,
  no address and no credential, and a refusal of every socket creation inside the process. The operating system
  does not block the network of the process; limiting it is the job of the operator (FR-080).
- **Reserved names (T163).** "A release tag" of FR-020 is any tag of the repository at the address
  `https://github.com/opsmill/infrahub-sync`, compared exactly (no `.git`); an adapter release tag
  (`adapters/<name>/<version>`) and a Sync release tag both count.

The points that the earlier text of this section left open are answered:

- "To check in the first task of the plan": the admission rule allows the second kind of job with no change.
- "Two ways remain" for the read of a Git source: the `git` program in the runtime image (second session).
- The conflict between decisions D and I: the download step is a step of the worker outside the build process
  (second session), and the build process receives no credential.
- "Whether the decision asks for" a limit of the network enforced by the system: no; the operator documentation
  says that limiting the network is the job of the operator.
- The local projects of the handoff: refused (FR-075); `local-projects` is removed.
- The package index of the image build and of CI for `ipfabricsync`: the caller passes the isolation index as an
  additional index (fifth session).

## R26. How other tools configure the package index, the proxy and the certificates (2026-12-02)

The product owner moved the build network of a worker to the deployment on 2026-12-02 ([spec.md](./spec.md),
second session of 2026-12-02). Before that decision, the configuration of the same values in other tools was
reviewed. The summary below is what each source says; a point that the source does not confirm is marked.

### Package installers and Git

- **uv** reads the default index from `UV_DEFAULT_INDEX`, the user name and password of a named index from
  `UV_INDEX_<NAME>_USERNAME` and `UV_INDEX_<NAME>_PASSWORD`, a netrc file, or `uv.toml`. It reads the certificates
  from `SSL_CERT_FILE`, or the system store with `UV_NATIVE_TLS`.
  [Environment variables](https://docs.astral.sh/uv/reference/environment/),
  [certificates](https://docs.astral.sh/uv/concepts/authentication/certificates/).
    - That uv reads `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY` and `no_proxy` was found in the uv 0.12.9 program, not
      in uv's documentation. The runtime image pins uv 0.9.7, so the test of task T190 runs the pinned version
      through a local proxy.
- **pip** reads the index from `PIP_INDEX_URL` or `pip.conf`, and the certificates from `PIP_CERT`.
  [Corporate environments](https://build.pypa.io/en/latest/how-to/corporate-environments.html).
- **git** reads the proxy from `https_proxy` and `no_proxy`, or from `http.proxy`, and the certificates from
  `GIT_SSL_CAINFO`. [http configuration](https://code.googlesource.com/git/+/HEAD/Documentation/config/http.adoc).

### Self-hosted automation tools

- **GitLab Runner**: the proxy is in the environment of the runner service or in `config.toml`; the certificates are
  a `tls-ca-file` or a mounted certificate directory. [Proxy](https://docs.gitlab.com/runner/configuration/proxy/),
  [self-signed certificates](https://docs.gitlab.com/runner/configuration/tls-self-signed).
- **Renovate, self-hosted**: the registries and their credentials are `hostRules` in the configuration of the bot.
  The standard proxy variables are used; Renovate's official documentation was not found to confirm it.
  [Private packages](https://docs.renovatebot.com/getting-started/private-packages).
- **Ansible AWX and Ansible Automation Platform**: the index is set with `pip.conf` or `PIP_INDEX_URL` when the
  execution image is built; the proxy is in `AWX_TASK_ENV`; a certificate bundle comes from a Secret
  (`bundle_cacert_secret`).
  [Egress proxy](https://docs.redhat.com/en/documentation/red_hat_ansible_automation_platform/2.5/html/operating_ansible_automation_platform/assembly-configure-egress-proxy).
- **Kubernetes and OpenShift**: settings in a ConfigMap and secrets in a Secret; the cluster-wide proxy of OpenShift
  sets the proxy variables in pods; a ConfigMap labelled `config.openshift.io/inject-trusted-cabundle` receives the
  trusted certificate bundle of the cluster.
  [Custom PKI](https://docs.redhat.com/en/documentation/openshift_container_platform/4.16/html/networking/configuring-a-custom-pki).
- **Dependabot**: the registries are in `dependabot.yml`, and their credentials in the secret store of the platform,
  because GitHub runs the job.
  [Private registries](https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/manage-your-dependency-security/configure-private-registries).
- **Jenkins**: the only self-hosted tool found with the proxy in its web interface (Manage Jenkins, System). Its
  issue tracker has reports of tools that do not use that proxy.
  [HTTP proxy configuration](https://www.jenkins.io/doc/book/system-administration/http-proxy-configuration/).

### Sites with no network

- Grafana installs a plugin from a `.zip`.
  [Plugin install](https://grafana.com/docs/grafana/latest/administration/plugin-management/plugin-install/).
- Airflow builds a custom image. [Building the image](https://airflow.apache.org/docs/docker-stack/build.html).

### What Sync takes from it

- Every tool above except Jenkins sets the proxy and the certificates in the environment or the configuration
  files of the host or of the service, not in its own API. Sync does the same: the worker reads them from its
  environment (FR-068, FR-073a).
- The proxy variables are the standard ones, which `uv` and `git` read; the worker copies them into the environment
  of each process, because each process starts with an environment built for it (FR-073).
- The user names and passwords of the indexes come from one netrc file of the deployment's secrets. uv reads netrc
  files too, but the worker reads the file itself and gives each `uv` process the values of its one index, so a
  password reaches only the host of its index.
- A site with no network installs prebuilt files, as Grafana installs a plugin `.zip`; prebuilt-only mode refuses
  the rest (FR-068a).

## R27. The source of a version is stored in PostgreSQL, not in S3 (2026-12-07)

Added on 2026-12-07. File references are to the head of `feat/git-only-adapter-alpha` on that day.

**Decision**: the Sync API fetches the source of a version from Git during the install request, once for each
version, and stores it in PostgreSQL. Each version has one row, written in the same transaction as the version row and
the history entry ([spec.md](./spec.md), session 2026-12-07, answers to questions 2 and 3; FR-062, FR-091). The row
holds:

- the adapter directory;
- the root `pyproject.toml` and `uv.lock` of the workspace;
- the workspace members that the adapter uses.

It holds no wheel. Sync records its SHA-256. A size limit refuses an install whose source is too large. No adapter
object is written to S3. A sync worker reads the row from the product store and checks its SHA-256 before it installs
the version (FR-030c).

**Reasons that the sources give**:

- The source row, the version row and the history entry are written in one transaction (spec.md, answer to
  question 3). Record 0067 states that no other reason is recorded for PostgreSQL over S3.
- The product owner compared the stored source to the local copy of a repository that Infrahub keeps (spec.md,
  session 2026-12-05, decision 3).
- The fetch happens once for each version, so runs and the pre-heat never contact Git, and the token of the adapter
  source never leaves the Sync API (answer to question 2).

**Facts from the code**:

- The earlier model stored a source archive in S3 under `adapter-sources/<sha256>/archive`
  (`put_source_archive`, `infrahub_sync/product_store/store.py:9738`; `source_archive_key`, line 10889). The handoff
  found no delete for it ("Cleanup").
- A sync worker already has the settings of the product store (`<<: *sync-storage`, `docker-compose.yml:345`), so
  it can read the stored source with no request to the Sync API.
- The alpha commit `43e1c591e` stored no source. A worker that lacked a directory asked the Sync API to fetch the
  tree from Git again for its run (`read_run_git_source`, `infrahub_sync/service/credential_client.py:299`; the
  route at `infrahub_sync/service/credential_routes.py:197`).
- The alpha has a size limit for a source archive, `INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES`, with a default of
  16 MiB (`infrahub_sync/adapter_files/source_archive.py:99`).

**Rejected**:

- Store the source in S3 (handoff, question 3). The product owner chose PostgreSQL.
- Store no source, and fetch from Git again when a worker lacks a directory (the alpha commit). The product owner
  chose the decisions of 2026-12-05 over the alpha (spec.md, session 2026-12-07, first answer).
- A sync worker fetches from Git as a job (handoff, question 2). It keeps the Sync API with no outbound access. The
  product owner chose the Sync API.

**Not known**: the name and the default of the size limit; where a deployment with a SQLite product store keeps the
stored source (spec.md, Open Questions).

## R28. A worker checks its installed directory against a local manifest, not a digest in PostgreSQL (2026-12-07)

Added on 2026-12-07.

**Decision**: each sync worker builds the directory of a version in a scratch location from verified inputs:

- the stored source, checked against its SHA-256 in PostgreSQL;
- each wheel, checked by `uv --require-hashes` against the lock.

The worker then computes the digest of the directory, writes it to a manifest next to the directory, and publishes
both by atomic rename. Each run computes the digest again and compares it with the manifest before the import
([spec.md](./spec.md), answer to question 4; FR-027, FR-030c; record 0070).

**Reason**: the directory differs between processor types, so one digest for every worker cannot match.

- `prepare_directory` (`infrahub_sync/adapter_files/git_runtime.py:87`) installs the wheels that the lock records for
  the target of the machine that runs it, copies the files of the adapter, and writes a declaration that holds the
  `python_tag` and `platform` derived from those wheels (lines 130-136). It then computes one digest over every file
  of the directory (`directory_digest`, line 53).
- `linux/amd64` and `linux/arm64` install different wheels for an adapter that carries compiled libraries, such as
  `ipfabricsync` and `msgraphsync` (the comment of `sync-worker`, `docker-compose.yml:373-376`). The files, the
  declaration and the digest then differ.
- In the alpha, the build worker ran `prepare_directory` (`infrahub_sync/service/adapter_build_flow.py:679`) and
  its digest became the checksum of the version row. A run compares the digest of its directory with that checksum
  (`infrahub_sync/adapter_files/loading.py:537`). On a worker of the other processor type, the directory it
  prepares fails that comparison, and `acquire_git_directory` refuses it with "the recovered Git adapter differs
  from its registered digest" (`infrahub_sync/adapter_files/unpacked_copies.py:247-249`). This follows from
  reading the code; it was not run on a worker of the other processor type.

A manifest that each worker writes for its own directory works on any processor type. The inputs are still bound to
PostgreSQL: the stored source by its SHA-256, and the wheels by the SHA-256 values of the lock.

**What the check does not do**: it finds a partial, stopped or damaged directory. It does not protect against an
installed adapter that rewrites both the directory and the manifest. Such an adapter already holds the credentials of
the worker (record 0070). Record 0061 compared each copy with an adapter file that the run had just verified against
the database, so the protection is narrower than before.

**Rejected**:

- One digest of the directory in PostgreSQL (the alpha commit). It fails across processor types.
- Keep the wheel files and check each one against the hash of the lock before each install (handoff, "Risks"). The
  product owner chose the manifest; record 0070 states that no other reason is recorded.
- Compare the directory with a verified adapter file before each use (research R24). There is no adapter file in the
  new model (decision 2 of 2026-12-05).

**Not known**: what a run does after it finds a directory that does not match its manifest (FR-030c). The time of the
digest on each run for the largest adapter is not measured (plan.md, "Technical Context").

## R29. Workers learn of a new active version through `LISTEN` and `NOTIFY` (2026-12-07)

Added on 2026-12-07.

**Decision**: the install transaction sends a PostgreSQL notification (`NOTIFY`). Each sync worker keeps one
connection that listens (`LISTEN`) and pre-heats when a notification arrives. At its start and after each
reconnection, the worker reads all active versions, so a notification sent while it was disconnected is not lost.
With a SQLite product store, the worker reads the active versions at its start only ([spec.md](./spec.md), answer to
question 16; FR-094; record 0070).

**Reasons that the sources give**:

- The product owner said: "the api should send a message to the worker rather than having the worker polling all
  the time".
- Several Sync API replicas work, and no new service is needed (spec.md, answer to question 16).
- A Prefect flow run goes to one worker of the pool, so the Sync API cannot reach every worker through a flow run
  (handoff, "Pre-heat").

**Facts from the code**:

- `psycopg` is already a dependency of the service (`infrahub_sync/service/apply_guard.py:33`,
  `infrahub_sync/service/health.py:35`), and a sync worker has the settings of the product store
  (`docker-compose.yml:345`).
- The worker process runs the alive-file writer beside the Prefect polling loop (`run_with_alive_file`,
  `infrahub_sync/service/worker.py:626`). An install runs `uv` through `run_in_process_group`
  (`infrahub_sync/adapter_files/process_group.py:68`), which waits without giving control back. The pre-heat
  therefore cannot run on the event loop of the worker; the handoff proposed a thread or a child process.
- The child command of the worker admits only the fixed service command and trusts no data of the Prefect server
  (FR-029).

**Rejected**:

- Each worker polls the product store at an interval (handoff, "Pre-heat", and question 16). The product owner
  rejected it in the words above.
- A long-poll request from each worker to the Sync API, and Prefect events: no source records these options or a
  reason about them.

**Not known**: what the notification carries. The plan proposes that it carries nothing that the worker trusts, and
that the worker reads the active versions from the product store; the sources do not decide it.

## R30. Installed directories live on a disk volume, not on a tmpfs (2026-12-07)

Added on 2026-12-07.

**Decision**: the installed directories and the `uv` cache of a sync worker are kept on one disk volume that allows
the execution of compiled libraries: a named volume in Compose, and an `emptyDir` or a persistent volume in
Kubernetes. They replace the tmpfs of 512 MiB ([spec.md](./spec.md), answer to question 13; FR-030a; record 0070).

**Reasons that the sources give** (spec.md, answer to question 13):

- Time to the first run after a restart: a restart that keeps the volume finds its versions ready, so the first run
  does not wait for a download.
- The page cache: runs read files that are used often from the page cache of the kernel.
- Hard links: because the directories and the cache share one file system, `uv` links files instead of copying them.

**Facts from the code**:

- At the head of the branch, the directories of the worker are on a tmpfs of 512 MiB that allows execution
  (`docker-compose.yml:385`). Its comment sizes it for two adapter files at the unpacked limit of 256 MiB, and
  states that `msgraphsync` unpacks to about 142 MiB (lines 376-379).
- The `uv` cache of the alpha is `/var/lib/infrahub-sync/adapters/uv` (`DEFAULT_CACHE_DIRECTORY`,
  `infrahub_sync/adapter_files/loading.py:165`; `infrahub_sync/service/git_adapter_runtime.py:63`). That path is on
  the scratch tmpfs `/var/lib/infrahub-sync` (`docker-compose.yml:382`), another mount than the directories. The
  handoff states that a cache on another mount means copies instead of hard links, which doubles the memory a tmpfs
  uses ("Pre-heat").
- T106 measured the unpack of `msgraphsync` at about 0.974 s of a load of 1.15 s (research R24). There is no unpack
  in the new model; the time of an install by a run is the open spike of plan.md.

**Not verified**: that the pinned `uv` 0.9.7 links files from its cache into a `--target` directory on the same file
system. Nothing on this branch measures it.

**Rejected**:

- Keep the tmpfs. The handoff asked whether every active version fits in it (question 13). Record 0070 states that
  no size measurement is recorded.
- A persistent volume for the cache only (handoff, "Pre-heat", proposed). The cache would be on another mount than
  the directories, so `uv` copies.

**Not known**: whether the setting keeps the name `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`, and whether a limit on the size
of the volume stays (FR-030a, FR-030c).

## R31. The run check compares version ranges, so a Sync release and its adapters need no circular order (2026-12-07)

Added on 2026-12-07.

**Decision**: the check of a run, of an install and of the release CI compares ranges, not exact versions. It refuses
a version in three cases ([spec.md](./spec.md), answer to question 21; FR-015, FR-027, FR-098; record 0068):

- the running Sync is outside the version's `sync_versions` range;
- a library that the adapter carries requires a library that Sync provides, at a version that the running Sync does
  not satisfy;
- the adapter carries a library that Sync now provides.

A Sync release follows four steps: fix `infrahub_sync/provided_libraries.json`; lock and tag the adapters in
`opsmill/infrahub-sync-adapters`; update the release list and check it with `version_causes` in CI; publish Sync and
build the image.

**Reason**: the handoff (question 21) found the order undefined. Each adapter lock of `opsmill/infrahub-sync-adapters`
resolves `infrahub-sync` from PyPI (`adapters/netbox/uv.lock:281` in that repository at `8d4c6f3`), and the list of a
release must name adapter tags that already exist. If
an adapter needed the new Sync on PyPI before its lock, and Sync needed the new tags before its release, neither could
go first. With a range check:

- An adapter does not need the new Sync on PyPI. Its `sync_versions` range admits the new release, and Sync is never
  installed from an adapter lock (spec.md, answer to question 21).
- The lock walk leaves out `infrahub-sync` and every provided library (`_walk`,
  `infrahub_sync/adapter_files/lock.py:380-381`), so the version of Sync in a lock is never installed or compared.
- The adapters are locked against the versions of `provided_libraries.json` on the release branch, as
  `invoke adapters.lock` does today with `--upgrade-package` (`provided_library_pins` and `lock_command`,
  `tasks/adapters.py:200-215`).

**Facts from the code**:

- `version_causes` (`infrahub_sync/service/adapter_health.py:87`) refuses a version outside its `sync_versions` range
  (`adapter-sync-version-unsupported`) and adds the library causes of `check_stored_libraries`.
- `_requirement_findings` (`infrahub_sync/adapter_files/libraries.py:510`) compares with
  `requirement.specifier.contains` (`_satisfies`, line 505), which is a range. It gives:
    - `adapter-library-provided` when a carried library is a provided library (lines 528-533);
    - `adapter-library-version` when a requirement of a carried library is not met by the provided version or by
      the carried version (lines 546-561);
    - `adapter-library-missing` when a requirement names a library that Sync does not provide and the adapter does
      not carry (lines 562-567).
- The ranges come from the stored libraries of the version, which `stored_libraries` (`libraries.py:408`) builds
  from the `Requires-Dist` of the installed wheels. `uv.lock` records the names of the dependencies of a library from
  an index, without their ranges (for example `pynetbox`, `adapters/netbox/uv.lock:665-668`).

**Rejected**: a CI check that the lock of each listed adapter agrees with `provided-libraries.json`. It was the text
of the release order in [spec.md](./spec.md) before commit `42574805b`, which replaced it with the `version_causes`
check.

**Not known**:

- Where an install takes the ranges of the carried libraries, now that the Sync API stores no wheel. *Decided on
  2026-12-07: see R33.*
- Whether `adapter-library-missing` stays. The sessions name three cases, and the code gives a fourth. *Decided on
  2026-12-07: it stays; see R33.*

## R32. A trial of one workspace lock for ten adapters (2026-12-07)

Added on 2026-12-07. The facts are from [brief-adapters-workspace.md](./brief-adapters-workspace.md), "Facts checked
on 2026-12-07": a trial in a scratch clone of `opsmill/infrahub-sync-adapters` at `c1d2b95`. Nothing was pushed.

**Decision**: `opsmill/infrahub-sync-adapters` becomes one uv workspace with one root `pyproject.toml` and one root
`uv.lock` ([spec.md](./spec.md), session 2026-12-05, decision 6). The product owner said it is "to solve the
duplicate and path issue", for example `peeringmanager`, which uses `genericrestapi`, and that it is not meant for
isolation. The design of the workspace is in the brief and outside this specification.

**What the trial found**:

- One root `pyproject.toml` with `members = ["adapters/*"]` and `package = false` gave one `uv.lock` for the ten
  projects. `uv lock` resolved 111 packages in under a second.
- `ipfabricsync` takes `urllib3-future` from its own index through `[tool.uv.sources]` and `[[tool.uv.index]]` in its
  own `pyproject.toml`. In the workspace lock, `urllib3-future` stayed at `2.25.909+isolation` from
  `https://jawah.github.io/urllib3.future/isolation/simple/`.
- The members appear in the root lock with `editable` sources, for example
  `infrahub-sync-genericrestapi 1.0.0 {editable = "adapters/genericrestapi"}`. `lock.py` refuses such sources today
  (`_LOCAL_SOURCES`, `infrahub_sync/adapter_files/lock.py:71`; `check_sources`, lines 419-438).
- The lock records `pynetbox` twice, split by Python version (`python_full_version >= '3.12'` and `< '3.12'`). The
  walk of `lock.py` evaluates markers for the target (`libraries`, lines 406-417), so it takes one entry for the
  Python of the image; this is not tested on the workspace lock.
- The trial did not hold the provided libraries at the versions of `provided_libraries.json`, as
  `invoke adapters.lock` does for each project.

**What it means for this specification**:

- R16 kept one lock for each project because the `ipfabric` and `slurpit` clients conflict with the service profile.
  The trial did not hold the versions of the service profile, so it does not show that this reason is gone. Whether
  one workspace resolution fits those versions for every adapter is not known.
- The stored source of FR-091 holds the workspace members that an adapter uses. That needs the member rule of
  `lock.py`, which the brief describes. Until the workspace exists, this specification is tested with one lock for
  each project (spec.md, Dependencies).
- How a sync worker reads the index of `urllib3-future` is not known (FR-066, FR-082).

**Rejected**:

- One lock for each project, with no workspace (R16; the repository at `8d4c6f3`). The product owner chose the
  workspace.
- A copy of the Generic REST code in `peeringmanager` and in `webex` (handoff, "Facts about
  `opsmill/infrahub-sync-adapters`"). The copies are removed; both depend on `genericrestapi` as a member.

## R33. The Sync API reads the metadata of each locked wheel during the install (2026-12-07)

Added on 2026-12-07. Decided by the product owner on 2026-12-07, after plan.md raised the point.

**Decision**: during the install request, the Sync API reads the metadata of each locked wheel from the package
index. It uses the PEP 658 metadata file, and checks it against the hash that the index gives for that file. It
downloads the wheel when a mirror does not serve that file, and checks the wheel against the hash of the lock. It
stores the requirements of each library with its version, and keeps no wheel.

A worker checks the stored requirements against the installed wheels (decided by the product owner on 2026-12-07).
When a worker installs the version, it reads the `METADATA` of the installed wheels, which match the hashes of the
lock, and compares their requirements with the stored requirements. A difference refuses the version on that worker
and is reported as a pre-heat error is (FR-095).

**Reason**: the checks of an install (FR-015) and of a run (FR-027, `version_causes`) compare the ranges that each
carried library requires with the libraries that Sync provides (R31).

- `stored_libraries` (`infrahub_sync/adapter_files/libraries.py:408`) builds those ranges from the `Requires-Dist`
  of installed wheels. In the earlier model, the build worker had the wheels.
- `uv.lock` records the names of the dependencies of a library from an index, without their ranges (for example
  `pynetbox`, `adapters/netbox/uv.lock:665-668`).
- The Sync API stores no wheel (FR-091), so it must read the ranges from the index.

**Consequences**:

- The install checks that every locked file exists for both processor types. A missing file is found at install,
  not by the pre-heat or the first run (the handoff's risk "Errors found by `uv` instead of the install").
- An install needs the package index to be reachable from the Sync API, in addition to Git. The Sync API reads the
  package index settings of FR-068 from step 26 of plan.md.
- No code of a library runs: the Sync API reads metadata files and wheel archives as data (FR-064).
- The stored requirements serve four causes of refusal. Besides the three cases of FR-015, `adapter-library-missing`
  stays a cause of refusal (decided by the product owner on 2026-12-07): a carried library requires a library that
  Sync does not provide and the adapter does not carry (`_requirement_findings`, `libraries.py:562-567`).

**Rejected**:

- The first worker that installs the version reports the requirements after its install. The ranges would not be
  known when the install checks and makes the version active.
- Read exact versions from the lock and compare them with the provided libraries. That brings back the loop between
  the release of Sync and the releases of its adapters that the range check removes (R31).
- Always download the wheels at install, so that each metadata file is checked against the hash of the lock.
- Trust the metadata file that the index serves, with no further check.

**Why a worker checks**: the lock records the SHA-256 of each wheel, not of its PEP 658 metadata file, so the hash
that the index gives binds the metadata file to the index only. The `METADATA` of an installed wheel is bound to the
lock by `uv --require-hashes`, so the check on the worker binds the stored requirements to the lock.

## R34. Time of a first install of `msgraphsync` (2026-12-07)

Added on 2026-12-07 by task T213. It answers the point "Spike still open" of [plan.md](./plan.md) and the matching
Open Question of [spec.md](./spec.md). No product code changed.

**How it was measured**:

- A throw-away script, kept outside the repository, called `prepare_directory`
  (`infrahub_sync/adapter_files/git_runtime.py:87`) with the inputs that `recover_git_directory`
  (`infrahub_sync/service/git_adapter_runtime.py`) builds:
    - the files of `adapters/msgraphsync` at commit `9f4028fd6`, read with `project_files` and checked with
      `check_source`;
    - the target from `target_of(packaged_provided_libraries(), platform.machine())`;
    - the default package index setting (`https://pypi.org/simple/`), the default archive limits and the default build
      time limit.
- The code of the worktree ran from a read-only mount that came first on `PYTHONPATH`; the script printed the path
  of the imported `infrahub_sync` to show it.
- `uv` reached the public Python Package Index through a local HTTP proxy that accepts `CONNECT`, the one of
  `tests/adapter_files/connect_proxy.py`, started in the same container and named in `HTTPS_PROXY` and `HTTP_PROXY`.
  Each first install opened 48 tunnels, to `pypi.org:443` and `files.pythonhosted.org:443`.
- The work directory and the `uv` cache were on one Docker named volume (a disk, as R30 sets), never on a macOS
  folder mount.
- Each first install used a `uv` cache directory that did not exist yet, as on a new worker. The second install
  used a new work directory and kept the cache of the last first install.
- `prepare_directory` computes `directory_digest` once at its end, so each install time includes one digest. The
  digest was then timed 5 more times over the installed directory, first with the page cache warm, then after the
  script cleared the page cache of the Docker virtual machine (`/proc/sys/vm/drop_caches`) before each run.
- Host: Apple M5 Pro, macOS, OrbStack 7.2.9 (Docker 29.8.2) with 9 processors and 21.5 GiB of memory for its virtual
  machine. `uv` 0.9.7, Python 3.13.15, glibc 2.36. The network was the network of the measuring computer, not a
  data centre network.

**Results**:

| Measurement | `linux/arm64`, native | `linux/amd64`, emulated |
| --- | --- | --- |
| Image | `infrahub-sync:git-runtime-a8-local` (local build) | `registry.opsmill.io/opsmill/infrahub-sync:3.0.0a7` with `uv` 0.9.7 for amd64 mounted (the image has no `uv`) |
| First install, empty `uv` cache (3 runs) | 5.65 s, 6.07 s, 6.14 s | 16.88 s, 18.91 s, 14.83 s |
| Second install, `uv` cache kept | 2.51 s, no connection to the index | 10.50 s, no connection to the index |
| Locked libraries installed | 24 | 24 |
| Installed directory | 141.7 MiB (148,590,782 bytes), 17,511 files, 28,114 entries with the directories; 180 MiB on disk | 140.6 MiB (147,404,057 bytes), 17,511 files, 28,114 entries; 179 MiB on disk |
| `uv` cache after the installs | 195 MiB on disk | 194 MiB on disk |
| `directory_digest`, page cache warm (5 runs: min, median, max) | 0.59 s, 0.60 s, 0.67 s | 1.71 s, 2.70 s, 3.48 s |
| `directory_digest`, page cache cleared before each run (5 runs) | 0.80 s, 0.96 s, 1.30 s | 2.67 s, 2.95 s, 3.65 s |

Every install on one processor type gave the same digest.

**What it means for this specification**:

- A run that installs `msgraphsync` itself on `linux/arm64` adds about 6 seconds on this network, and about
  2.5 seconds when the `uv` cache of the worker still holds the wheels.
- The digest that a run computes before each import (FR-027) takes about 0.6 seconds on `linux/arm64` with a warm
  page cache and up to 1.3 seconds with a cleared one. SC-008 sets 1 second for loading a version that the pre-heat
  installed. For `msgraphsync`, the digest alone uses most of that second with a warm cache. With a cleared cache,
  the median was 0.96 s and the slowest run took 1.30 s, over the limit. The import of the adapter comes on top of
  the digest, so loading `msgraphsync` within 1 second is not shown.
- The `linux/amd64` times are from emulation by the arm64 host and are not representative of a native amd64
  computer. The size of the directory and the set of wheels are valid for amd64. A native `linux/amd64` measurement
  was not made; no amd64 computer was available.

**Not measured**:

- An install through a proxy on a data centre network, or through a package index mirror.
- The time of the import of the adapter after the digest.
- A native `linux/amd64` computer.
