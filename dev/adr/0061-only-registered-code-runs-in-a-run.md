# 61. Only registered code runs in a run

**Status**: Accepted; partly superseded on 2026-12-07 by [ADR 0067](0067-adapters-are-installed-from-git-and-stored-in-the-product-store.md), [ADR 0068](0068-the-last-installed-version-is-active-and-a-release-migrates-its-pinned-adapters.md), [ADR 0069](0069-the-infrahub-and-generic-rest-adapters-leave-the-sync-package.md) and [ADR 0070](0070-sync-workers-pre-heat-on-a-notification-and-check-a-local-manifest.md); supersedes [ADR 0006](0006-resolve-remote-configurations-file-by-file.md) and [ADR 0007](0007-canonical-plan-fingerprint-as-equivalence-oracle.md), and partly supersedes [ADR 0005](0005-translate-run-failures-only-at-the-remote-boundary.md), by retiring the direct Prefect flow
**Date**: 2026-11-26, amended 2026-12-16 (see [Amendment, 2026-12-16](#amendment-2026-12-16-the-direct-prefect-flow-is-retired))
**Source**: `dev/specs/031-registered-adapters/spec.md` (FR-015, FR-026 to FR-030f, FR-032a),
`dev/specs/031-registered-adapters/research.md` (R3, R10, R15, R23, R24, R25),
`dev/specs/031-registered-adapters/contracts/adapter-file.md`,
`dev/specs/031-registered-adapters/contracts/http-api.md` (Run refusals at start)

## Context

Before specification 031, the worker of a registered run resolved its source adapter from installed
code (`resolve_installed_adapter_class` and `resolve_installed_model_base` in
`infrahub_sync/plugin_loader.py`). That resolution excluded file paths, `INFRAHUB_SYNC_ADAPTER_PATHS` and
the configuration directory, but it accepted any installed distribution:

- A directory on the import path that holds a `*.dist-info` directory counts as installed for the checks
  of that resolution.
- An entry point of the group `infrahub_sync.adapters` is tried before the module of the Sync package.

Record 0058 makes each maintained source adapter a registered file that carries its own third-party
libraries. If a run kept the resolution above after it put such a file on its import path, a carried
library could publish an adapter entry point and replace the adapter that the configuration names.
Registering an adapter selects code that runs on the worker with the credentials of the source and of
the destination, so what a run loads has to be exactly what an administrator registered and what
validation accepted.

## Decision

- **A run loads only the registered adapter version of its configuration.** The process of a run loads
  the version of its adapter that is active when the run starts (record 0062), from the adapter
  file stored for that version, and from nothing else. It does not use the plugin loader, entry points,
  file paths, the working directory or a package installed next to Sync. The destination is the
  Infrahub adapter of the Sync package, imported by name, never through an entry point.
- **The step runs before any read and before any credential.** It runs in the worker's execution
  context, after the check of the package checksum and before the stored credentials are requested, so a
  run whose adapter cannot be verified receives no credential value. It runs once for each process,
  only when the stage reads the source, and only when the source is not `infrahub`.
- **The step verifies, in order**:
    1. the stored package does not set `source.adapter`
    2. the adapter has an active version, and its file is not removed
    3. the adapter version supports the running Sync version, the libraries it requires are still
       provided by this Sync release, and its tags fit the interpreter of the worker
    4. the configuration version was validated with the active version, or validates now
    5. the size and SHA-256 of the file, read from the cache of the worker or from the object store,
       match the record
    6. the directory that the worker unpacks into allows loading compiled code, when the file holds
       compiled code
- **The worker imports only from the unpacked file.** It appends the unpacked directory to the import
  path, so a module of Sync is never replaced, and refuses the run when a class that the declaration
  names was not loaded from that directory.
- **A refusal ends the run before any read.** Each refusal has the failure type `adapter_unavailable`
  and one cause code. The failure record holds no content of the file, no member name and no value of a
  setting.
- **Sync checks a file at registration without running it.** The Sync API reads the archive and the
  declaration, and refuses a file that would collide with a module of Sync, of a provided library or of
  the standard library, that carries a member nothing accounts for or a file that Python would run or
  import by itself, that carries a library declaring an adapter entry point, or that does not fit the
  provided libraries or the platform.
- **A start installs only listed files.** The bootstrap job installs or adds a file of the image only when
  the list that the image build wrote names its SHA-256. A file that a derived image or a mounted directory
  adds is not installed.
- **The adapter is not delivered through Prefect.** The worker reads the record from the product
  database and the file from the object store. The rule that the worker admits only the fixed service
  command, and trusts no data of the Prefect server, is unchanged.
- **One process for each run is the isolation.** The adapter of one run is not visible to another run,
  and two runs at the same time can use files that carry different versions of the same library.
- **A kept unpacked copy is verified before each use.** When `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` is set,
  the worker keeps one unpacked copy of each file, named by its checksum. The code of a run runs as the
  same user as the worker and can write the copy, and no mechanism that keeps it from writing holds while
  both are the same user. So before each run that uses a copy, the worker compares it with the file that
  the run has just verified, from the archive and not from a record kept on the worker, and unpacks the
  file again when they differ.

## Consequences

- Each run that reads a source through a registered adapter records the adapter name, version and
  checksum it loaded, and `runs show` displays them.
- A file that is altered in the object store or in the cache of the worker is refused at run start with
  `adapter-checksum-mismatch`.
- An adapter installed next to Sync, through a package installer, an image or a volume, is not
  supported in a deployment.
- The direct Prefect flow is retired in 3.0. It found its adapters by name through the plugin loader
  and loaded no registered adapter file, so it refuses every request and names the registered run
  through the Sync API. A plan through Prefect is a registered run that the Sync API starts. The
  plugin loader is on no route of a deployment; it remains in the package for a run that is built
  without the Sync API, as some tests do.
- An adapter file with compiled code needs a directory on a mount that allows loading compiled code.
  The release Compose file gives the worker, and no other service, one memory-backed mount with the
  option `exec` and a size limit for this directory. The same directory for the Helm chart is planned
  outside specification 031.
- An upgrade of Sync that changes a provided library can make a registered adapter version unusable.
  The start then installs the version that the image carries; for an adapter that the image does not carry,
  Sync reports it at each start and refuses its runs until an administrator installs or rolls back.
- Loading adds the read, the hash, the unpack or the verification of the copy, and the import to each
  run. With a copy, the verification of the largest maintained file took about half the time of its
  unpack in a local measurement.

## Alternatives considered

**Keep the installed-code resolution for registered runs.** A carried library could publish an adapter
entry point, and a directory with a `*.dist-info` would count as installed. Rejected.

**An adapter in its own process, with its own complete set of libraries.** Rejected for specification
031 by the product owner; one process for each run is the isolation.

**A custom image or a mounted volume to deliver an adapter.** Rejected by the product owner: an adapter
release must not need a Sync release, and a Sync release must not need an adapter release.

**Deliver the file through Prefect.** It would make the worker trust data of the Prefect server, which
the admission rule of the worker forbids.

**Keep an unpacked copy that the run process cannot write.** No mechanism holds while the worker and the
process of a run are the same user. The comparison before each use is the fallback that the product owner
named for this case.

## Amendment, 2026-12-16: the direct Prefect flow is retired

This record retires the direct Prefect flow in 3.0: it refuses every request before it reads a
configuration. A run in a deployment is a registered run that the Sync API starts and a sync worker
runs. This retirement supersedes [ADR 0006](0006-resolve-remote-configurations-file-by-file.md) and
[ADR 0007](0007-canonical-plan-fingerprint-as-equivalence-oracle.md), and partly supersedes
[ADR 0005](0005-translate-run-failures-only-at-the-remote-boundary.md). The body above is unchanged and
records the decision as it was taken.
