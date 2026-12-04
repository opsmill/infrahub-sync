"""The build job in the worker: read the source, build the adapter file, and install it (spec 031, FR-062, FR-063).

``dev/specs/031-registered-adapters/contracts/adapter-file.md`` ("The build") and
``contracts/http-api.md`` ("The build job of the worker", "Build job causes") state the rules.

**How a worker takes a build job (research R25, decision C).** A build job runs in a flow run of the
service deployment, which the Sync API starts as it starts a run, with ``build_job_id`` as its one
parameter (:func:`build_job_parameters`). The admission rule of the worker
(``_admission_refusal`` in ``infrahub_sync/service/worker.py``, FR-029) does not change: it reads the
deployment, its entrypoint, its pull steps, the job variables and the job template of the pool,
never the parameters of the flow run, and the deployment states no parameter schema, so Prefect
checks the parameters against the signature of the service flow only. The service flow gains the
parameter ``build_job_id`` and hands such a flow run to :func:`run_build_job`. No loop that takes
``waiting`` jobs is needed.

**The steps of one job**, each failure ending the job ``failed`` with its cause and the event
``adapter.build_failed``:

1. The worker takes the job (``building``) with the deadline of its time limit
   (``INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS``); every program that the build starts gets the time left.
2. The access values of the job (:class:`BuildAccess`): the token of an adapter source, which the
   Sync API releases to the worker identity that took the job, with the address stored with it
   (``POST /api/worker/adapter-builds/{build_job_id}/credentials``, :func:`released_build_access`,
   FR-069). The worker asks for every job, a job of a source archive and a check included, so that
   prebuilt-only mode (``INFRAHUB_SYNC_SOURCE_BUILDS=false``) ends it with
   ``adapter-source-builds-disabled`` before any download (FR-068a). A token that the Sync API
   cannot decrypt ends the job with ``adapter-git-unavailable``. The package indexes of the build,
   their user names and passwords, the proxy and the certificates are not released: they are the
   build network of this worker, which the deployment sets in its environment
   (:func:`worker_build_environment`, FR-068, FR-073a). The index values that the release route
   still answers are not read.
3. The read of the source: a source archive from the object store, or the tree of a commit of an
   adapter source through the Git reader (:mod:`infrahub_sync.adapter_files.git_source`, T162). The
   rules of a source and the reserved names of T143 apply (``check_reserved_name``; a reserved name
   passes only for an adapter source whose stored address is the OpsMill repository, at a reference
   that the Git reader found to be a tag of it, T163). A job that runs ``--check`` on an adapter
   source stops here: it validates the configurations with the declaration only, and ends ``built``
   with the answer of the check, ``libraries_checked`` false; it stores no version, no file and no
   history entry (FR-055).
4. The one build code (:func:`infrahub_sync.adapter_files.build.build_source`, FR-081) for the
   platform and the Python of this worker: the download step
   (:mod:`infrahub_sync.adapter_files.worker_download`), then the build process
   (:mod:`infrahub_sync.adapter_files.worker_build`).
5. The install, as ``POST /api/adapters/install/file`` installs a prebuilt file: the checks of
   FR-015, the storage of the file and ``install_adapter_version`` of the product store (T131), with
   the source and the build job in the history entry. As the job enters this step, its deadline
   is renewed to the time limit of a build from now, so a slow install does not make the backstop
   end the job as lost. The job then ends ``built`` in one statement
   with the result of the install: the answer, or the refusal as an error envelope. Ending the job
   after the install, not before it, leaves no ``built`` job without a result when a worker
   disappears between the two: such a job stays ``building`` and the backstop ends it.

A job that the reconciler ended meanwhile (``adapter-build-worker-lost``) stays as it ended: the end
of the worker changes nothing. No access value, user name or password of an index, or proxy
address reaches a log line, a record, an event or the build process; each is registered with the
redaction registry of the flow run before any program runs.
"""

from __future__ import annotations

import os
import platform
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol

import structlog
from pydantic import ValidationError

from infrahub_sync.adapter_files.archive import ArchiveLimits
from infrahub_sync.adapter_files.build import PUBLIC_PACKAGE_INDEX, build_source
from infrahub_sync.adapter_files.build_network import proxy_environment, proxy_secret_values
from infrahub_sync.adapter_files.git_source import GitReadError, read_repository
from infrahub_sync.adapter_files.libraries import packaged_provided_libraries, target_of
from infrahub_sync.adapter_files.lock import LockError
from infrahub_sync.adapter_files.names import ImageAdaptersError, image_adapter_files
from infrahub_sync.adapter_files.process_group import Deadline, TimeLimitPassedError
from infrahub_sync.adapter_files.source_archive import (
    SourceArchiveError,
    check_source,
    read_source_archive,
    source_archive_limits,
)
from infrahub_sync.adapter_files.worker_build import BuildProcessError
from infrahub_sync.adapter_files.worker_download import (
    DownloadError,
    PackageIndex,
    PackageIndexSetting,
)
from infrahub_sync.product_store import (
    AdapterFileStoreError,
    AdapterVersionExistsError,
    BuildJobNotFoundError,
    BuildJobStateError,
    InstallSource,
)
from infrahub_sync.product_store.adapter_installs import EXPIRY_ACTOR, EXPIRY_REASON
from infrahub_sync.product_store.claim_proof import current_claim_proof, new_claim_proof, worker_claim_scope
from infrahub_sync.product_store.models import normalized_adapter_version

from .adapter_actions import INSTALL_OPERATION, install_result, refusal_result
from .adapter_checks import (
    AdapterFileRefusedError,
    check_adapter_file,
    check_reserved_name,
    is_opsmill_repository,
)
from .credential_client import BuildAccessUnavailableError, release_build_access
from .events import (
    ADAPTER_BUILD_FAILED,
    ADAPTER_INSTALL_REFUSED,
    ADAPTER_INSTALLED,
    ADAPTER_REMOVED,
    SYNC_BUILD_ACTOR,
    adapter_event,
)
from .orchestration import BUILD_JOB_PARAMETER, build_job_parameters
from .settings import (
    AdapterSettingsError,
    adapter_file_max_bytes,
    adapter_max_members,
    adapter_source_max_bytes,
    adapter_unpacked_max_bytes,
    build_package_indexes,
    build_timeout_seconds,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping

    from infrahub_sync.adapter_files.libraries import ProvidedLibraries
    from infrahub_sync.adapter_files.source_archive import AdapterSource
    from infrahub_sync.product_store import AdapterVersionChange, AuditEvent, BuildJob, ProductProjection
    from infrahub_sync.product_store.adapter_installs import AdapterAction

    from .credential_client import ReleasedBuildAccess

__all__ = [
    "BUILD_JOB_PARAMETER",
    "PUBLIC_PACKAGE_INDEX",
    "BuildAccess",
    "BuildEnvironment",
    "BuildJobFailedError",
    "ReadSource",
    "build_job_parameters",
    "git_source_reader",
    "no_released_access",
    "opsmill_release_tag",
    "public_index_setting",
    "released_build_access",
    "run_build_job",
    "run_worker_build_job",
    "worker_build_environment",
]

logger = structlog.get_logger(__name__)

_FAILED: Final = "adapter-build-failed"
_FIRST_REFUSAL_STATUS: Final = 400
_EXISTS_MESSAGE: Final = (
    "the adapter {name!r} already has a version {version!r} with another checksum; an adapter version does "
    "not change, so give the project another version"
)
_OBJECT_STORE_MESSAGE: Final = "the adapter file could not be stored, and nothing was recorded; send the install again"
_RECORD_MESSAGE: Final = "the declaration states a value that an adapter version cannot record"
_BUILDS_DISABLED: Final = "adapter-source-builds-disabled"
_BUILDS_DISABLED_MESSAGE: Final = (
    "building from source is turned off on this deployment (INFRAHUB_SYNC_SOURCE_BUILDS), so no source build runs"
)
_GIT_UNAVAILABLE: Final = "adapter-git-unavailable"
_ACCESS_MESSAGE: Final = "the Sync API did not release the access values of the build job ({code})"
_TIMEOUT: Final = "adapter-build-timeout"
_SETTINGS_INVALID: Final = "adapter-build-worker-settings-invalid"
_INVALID: Final = "adapter-source-invalid"


class BuildJobFailedError(Exception):
    """A build job fails with a cause of contracts/http-api.md ("Build job causes").

    ``library``, ``version`` and ``address`` are what the message of the job names. The message of
    the exception is for the log of the worker, never for the record.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        library: str | None = None,
        version: str | None = None,
        address: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.library = library
        self.version = version
        self.address = address


@dataclass(frozen=True)
class BuildAccess:
    """The access values of one build job that the Sync API releases: the token of an adapter source."""

    git_token: str | None = field(default=None, repr=False)

    @property
    def secret_values(self) -> tuple[str, ...]:
        """Return every access value, for the redaction of the output of a program and of the records."""
        return tuple(value for value in (self.git_token,) if value)


def no_released_access(_job: BuildJob) -> BuildAccess:
    """Return no access value: the access provider of a test that runs a build job with no Sync API.

    A worker asks the Sync API for every job (:func:`released_build_access`).
    """
    return BuildAccess()


def public_index_setting() -> PackageIndexSetting:
    """Return the default build network indexes: the public Python Package Index, with no user name and no password."""
    return PackageIndexSetting(PackageIndex(PUBLIC_PACKAGE_INDEX))


def released_build_access(
    job: BuildJob,
    *,
    worker_identity: str,
    release: Callable[[str, str], ReleasedBuildAccess] = release_build_access,
) -> BuildAccess:
    """Return the access values that the Sync API releases to this worker for ``job`` (FR-069).

    ``release`` sends ``POST /api/worker/adapter-builds/{build_job_id}/credentials`` with the
    identifier of this worker; it adds each value to the redaction registry of the flow run before
    it returns. The token keeps the address stored with it: the reader of an adapter source sends it
    to the address of the job only. The worker asks for every job, so that prebuilt-only mode stops
    a job of a source archive and a check too (FR-068a). The indexes are the build network of this
    worker (FR-068).

    Raises:
        BuildJobFailedError: ``adapter-source-builds-disabled`` when the Sync API is in prebuilt-only
            mode; ``adapter-git-unavailable`` for a token that the Sync API cannot decrypt;
            ``adapter-build-failed`` for another refusal, or for an adapter source whose released
            address is not the one of the job.
    """
    try:
        released = release(job.build_job_id, worker_identity)
    except BuildAccessUnavailableError as error:
        logger.warning("adapter build access not released", build_job_id=job.build_job_id, code=error.code)
        if error.code == _BUILDS_DISABLED:
            raise BuildJobFailedError(_BUILDS_DISABLED, _BUILDS_DISABLED_MESSAGE) from None
        if error.kind == "adapter-source":
            raise BuildJobFailedError(_GIT_UNAVAILABLE, str(error)) from None
        raise BuildJobFailedError(_FAILED, _ACCESS_MESSAGE.format(code=error.code)) from None
    if job.source_kind == "adapter-source" and released.source_address != job.adapter_source_address:
        # The token goes to the address that the job recorded, and to no other (FR-069).
        raise BuildJobFailedError(_FAILED, "the released address of the adapter source is not the one of the job")
    return BuildAccess(git_token=released.token)


@dataclass(frozen=True)
class ReadSource:
    """The files of a source that a reader read, the commit of an adapter source, and its tag.

    ``tag`` is the reference of the request when the reader found it to be a tag of the repository,
    and ``None`` for a commit identifier: :func:`opsmill_release_tag` reads it (FR-020, T163).
    """

    files: Mapping[str, bytes]
    commit: str | None = None
    tag: str | None = None


def opsmill_release_tag(job: BuildJob, read: ReadSource) -> bool:
    """Return whether the job reads the OpsMill repository at a release tag, the one source of a reserved name.

    The address is the one that the job copied from the adapter source, and must be
    :data:`~infrahub_sync.service.adapter_checks.OPSMILL_REPOSITORY` exactly. A release tag is any
    tag of that repository: only OpsMill creates a tag there, while GitHub serves the commits of a
    fork through the address of the parent repository, so a commit identifier alone never counts
    (FR-020, third session of 2026-11-30).
    """
    return (
        job.source_kind == "adapter-source"
        and job.adapter_source_address is not None
        and is_opsmill_repository(job.adapter_source_address)
        and bool(read.tag)
    )


class GitSourceReader(Protocol):
    """Reads the tree of a commit of an adapter source below its directory (T162).

    Raises :class:`BuildJobFailedError` with ``adapter-git-unavailable``,
    ``adapter-git-reference-not-found`` or ``adapter-source-directory-not-found``.
    """

    def __call__(self, job: BuildJob, token: str | None, *, work: Path, deadline: Deadline) -> ReadSource:
        """Read the source of ``job`` into memory."""
        ...


@dataclass
class BuildEnvironment:  # pylint: disable=too-many-instance-attributes
    """What a worker needs to run build jobs.

    ``worker_identity`` is the identifier of this worker in the work pool. ``machine`` is the
    processor type of this worker: the build targets the platform and the Python of the worker
    (spec.md, second session of 2026-11-30, answer 9). ``ca_bundle`` is the file of certificates
    that the worker trusts (``SSL_CERT_FILE`` after ``install_custom_ca_bundle``). ``scratch`` is
    the directory below which each job gets a new directory, removed after the job. ``setting``
    holds the package indexes of every build, with the user name and the password of each from the
    netrc file of the deployment, and ``proxy`` the proxy variables of the worker: both are the
    build network that the deployment sets (FR-068, FR-073a).
    """

    projection: ProductProjection
    worker_identity: str
    provided: ProvidedLibraries
    limits: ArchiveLimits
    source_max_bytes: int
    image_adapter_names: Collection[str]
    time_limit_seconds: float
    scratch: Path
    machine: str = field(default_factory=platform.machine)
    ca_bundle: Path | None = None
    setting: PackageIndexSetting = field(default_factory=public_index_setting)
    proxy: Mapping[str, str] = field(default_factory=dict)
    access: Callable[[BuildJob], BuildAccess] = no_released_access
    git_reader: GitSourceReader | None = None
    uv: str | None = None
    python: str | None = None
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))


def _reserved(environment: BuildEnvironment, release_tag: bool) -> Callable[[str, str], None]:
    return partial(
        check_reserved_name,
        image_names=environment.image_adapter_names,
        opsmill_release_tag=release_tag,
    )


def git_source_reader(
    *,
    limits: ArchiveLimits,
    ca_bundle: Path | None = None,
    program: str | None = None,
    proxy: Mapping[str, str] | None = None,
) -> GitSourceReader:
    """Return the reader of an adapter source of a worker: the ``git`` program, with the certificates and the proxy of the worker.

    ``limits`` are the limits of a source archive, which the files of the tree must keep. The token
    goes to the address that the job copied from the adapter source, and to no other (FR-069).
    ``proxy`` holds the proxy variables of the worker, which each ``git`` process takes (FR-073a).
    """

    def read(job: BuildJob, token: str | None, *, work: Path, deadline: Deadline) -> ReadSource:
        if job.adapter_source_address is None or job.git_reference is None:
            raise BuildJobFailedError(_FAILED, "a build job of an adapter source names no address or no reference")
        try:
            tree = read_repository(
                job.adapter_source_address,
                job.git_reference,
                job.directory,
                token=token,
                work=work,
                deadline=deadline,
                limits=limits,
                ca_bundle=ca_bundle,
                program=program,
                proxy=proxy,
            )
        except GitReadError as error:
            raise BuildJobFailedError(error.code, str(error)) from None
        except TimeLimitPassedError:
            raise BuildJobFailedError(_TIMEOUT, "the read of the adapter source passed the time limit") from None
        return ReadSource(files=tree.files, commit=tree.commit, tag=tree.tag)

    return read


def _source_failure(error: SourceArchiveError) -> BuildJobFailedError:
    library = error.details.get("library")
    return BuildJobFailedError(error.code, str(error), library=library if isinstance(library, str) else None)


def _read(
    environment: BuildEnvironment, job: BuildJob, access: BuildAccess, work: Path, deadline: Deadline
) -> tuple[AdapterSource, ReadSource]:
    """Read the source of the job and apply the rules of a source and the reserved names.

    Raises:
        BuildJobFailedError: the cause of a refusal, or ``adapter-build-failed``.
    """
    provided = environment.provided.versions
    try:
        if job.source_kind == "archive":
            if job.archive_sha256 is None:
                raise BuildJobFailedError(_FAILED, "a build job of a source archive names no archive")
            data = environment.projection.read_source_archive(job.archive_sha256, limit=environment.source_max_bytes)
            read = ReadSource(files={})
            source = read_source_archive(
                data,
                limits=source_archive_limits(environment.source_max_bytes),
                provided=provided,
                reserved=_reserved(environment, release_tag=False),
            )
            return source, read
        if environment.git_reader is None:
            logger.error(
                "adapter source cannot be read by this worker",
                build_job_id=job.build_job_id,
                adapter_source=job.adapter_source_name,
            )
            raise BuildJobFailedError(_FAILED, "this worker has no reader of an adapter source (T162)")
        read = environment.git_reader(job, access.git_token, work=work / "source", deadline=deadline)
        source = check_source(
            read.files, provided=provided, reserved=_reserved(environment, opsmill_release_tag(job, read))
        )
    except SourceArchiveError as error:
        raise _source_failure(error) from None
    except AdapterFileRefusedError as error:
        raise BuildJobFailedError(error.code, str(error)) from None
    return source, read


def _normalized(version: str) -> str:
    try:
        return normalized_adapter_version(version)
    except ValueError:
        return version


def _install_source(job: BuildJob, read: ReadSource) -> InstallSource:
    if job.source_kind == "archive":
        return InstallSource(
            kind="archive", details={"sha256": job.archive_sha256 or ""}, build_job_id=job.build_job_id
        )
    details = {
        "adapter_source": job.adapter_source_name or "",
        "address": job.adapter_source_address or "",
        "reference": job.git_reference or "",
        "directory": job.directory or "",
        "commit": read.commit or "",
    }
    return InstallSource(
        kind="adapter-source",
        details={key: value for key, value in details.items() if value},
        build_job_id=job.build_job_id,
    )


def _installed_event(job: BuildJob, now: datetime) -> Callable[[AdapterAction], AuditEvent]:
    def build(action: AdapterAction) -> AuditEvent:
        return adapter_event(
            ADAPTER_INSTALLED,
            actor=job.requested_by,
            operation=INSTALL_OPERATION,
            name=action.adapter_name,
            version=action.adapter_version,
            sha256=action.sha256,
            from_version=action.previous_version,
            reason=job.reason,
            source_kind=action.source.kind,
            git_commit=action.source.details.get("commit"),
            build_job_id=job.build_job_id,
            invalid_configurations=len(action.configurations_not_valid),
            created_at=now,
        )

    return build


def _expired_event(now: datetime) -> Callable[[AdapterVersionChange], AuditEvent]:
    def build(change: AdapterVersionChange) -> AuditEvent:
        version = change.version
        return adapter_event(
            ADAPTER_REMOVED,
            actor=EXPIRY_ACTOR,
            operation=INSTALL_OPERATION,
            name=version.adapter_name,
            version=version.adapter_version,
            sha256=version.sha256,
            reason=EXPIRY_REASON,
            created_at=now,
        )

    return build


def _install(
    environment: BuildEnvironment,
    job: BuildJob,
    read: ReadSource,
    content: bytes,
    *,
    checksum: str,
    secrets: tuple[str, ...],
) -> tuple[dict[str, Any], str | None]:
    """Install the built file as a prebuilt file is installed. Return the result of the install and its history entry.

    A refusal of the install is a result, not a failure of the job (contracts/http-api.md).
    """
    projection = environment.projection
    try:
        checked = check_adapter_file(
            content,
            checksum,
            limits=environment.limits,
            provided=environment.provided,
            machine=environment.machine,
            reserved=_reserved(environment, opsmill_release_tag(job, read)),
        )
    except AdapterFileRefusedError as error:
        return refusal_result(422, error.code, str(error), error.details), None
    try:
        new = checked.new_version(origin="api")
    except ValidationError:
        return refusal_result(422, "adapter-declaration-invalid", _RECORD_MESSAGE), None
    exists = refusal_result(
        409, "adapter-version-exists", _EXISTS_MESSAGE.format(name=new.adapter_name, version=new.adapter_version)
    )
    recorded = projection.read_adapter_version(new.adapter_name, new.adapter_version)
    if recorded is not None and recorded.sha256 != checksum:
        return exists, None
    now = environment.clock()
    try:
        projection.put_adapter_file(new.adapter_name, new.adapter_version, content)
        action = projection.install_adapter_version(
            new,
            actor=job.requested_by,
            reason=job.reason,
            source=_install_source(job, read),
            secrets=secrets,
            now=now,
            event_for=_installed_event(job, now),
            expired_event_for=_expired_event(now),
        )
    except AdapterFileStoreError:
        return refusal_result(503, "object-store-unavailable", _OBJECT_STORE_MESSAGE), None
    except AdapterVersionExistsError:
        return exists, None
    return install_result(action), action.history_id


def _check(
    environment: BuildEnvironment, job: BuildJob, source: AdapterSource, read: ReadSource, secrets: tuple[str, ...]
) -> BuildJob:
    """End a job that runs ``--check``: validate the configurations with the declaration only (FR-055).

    The job ends ``built`` with the answer of the check, as an install answers it with ``check``:
    ``libraries_checked`` false, no checksum and no history entry. No version, no file and no
    history entry is stored; only the record of the job.

    Raises:
        BuildJobFailedError: ``adapter-source-invalid`` when the declaration states a version that an
            adapter version cannot record.
    """
    projection = environment.projection
    try:
        version = normalized_adapter_version(source.declaration.version)
    except ValueError:
        raise BuildJobFailedError(
            _INVALID, "the declaration states a version that an adapter version cannot record"
        ) from None
    action = projection.check_adapter_declaration(
        source.declaration.name,
        version,
        source.declaration,
        source=_install_source(job, read),
        secrets=secrets,
    )
    logger.info(
        "adapter build job checked",
        build_job_id=job.build_job_id,
        adapter=action.adapter_name,
        version=action.adapter_version,
        invalid_configurations=len(action.configurations_not_valid),
    )
    return projection.end_build_job(
        job.build_job_id,
        worker_identity=environment.worker_identity,
        state="built",
        adapter_name=action.adapter_name,
        adapter_version=action.adapter_version,
        install_result=install_result(action, libraries_checked=False),
    )


def _end_failed(environment: BuildEnvironment, job: BuildJob, failure: BuildJobFailedError) -> BuildJob:
    return _record_failure(environment.projection, environment.worker_identity, job, failure)


def _record_failure(
    projection: ProductProjection, worker_identity: str, job: BuildJob, failure: BuildJobFailedError
) -> BuildJob:
    """End a job that this worker took ``failed`` with the cause of ``failure``, and write ``adapter.build_failed``."""
    try:
        ended = projection.end_build_job(
            job.build_job_id,
            worker_identity=worker_identity,
            state="failed",
            cause=failure.code,
            cause_library=failure.library,
            cause_library_version=failure.version,
            cause_address=failure.address,
        )
    except BuildJobStateError as error:
        logger.warning("adapter build job was ended before its worker ended it", build_job_id=job.build_job_id)
        return error.job
    assert ended.ended_at is not None
    projection.record_audit(
        adapter_event(
            ADAPTER_BUILD_FAILED,
            actor=SYNC_BUILD_ACTOR,
            operation="adapter-build",
            name=ended.adapter_name,
            version=ended.adapter_version,
            outcome="failed",
            cause=failure.code,
            reason=job.reason,
            build_job_id=job.build_job_id,
            created_at=ended.ended_at,
        )
    )
    return ended


def _build_and_install(
    environment: BuildEnvironment, job: BuildJob, work: Path, deadline: Deadline, secrets: list[str]
) -> BuildJob:
    """Run the steps of one job that this worker took. Return the ended job.

    Raises:
        BuildJobFailedError: the cause of the failure.
    """
    # The build network values first: before any program runs and before the Sync API answers.
    secrets.extend((*environment.setting.secret_values, *proxy_secret_values(environment.proxy)))
    access = environment.access(job)
    secrets.extend(access.secret_values)
    source, read = _read(environment, job, access, work, deadline)
    projection = environment.projection
    projection.record_build_source(
        job.build_job_id,
        worker_identity=environment.worker_identity,
        git_commit=read.commit,
        adapter_name=source.declaration.name,
        adapter_version=_normalized(source.declaration.version),
    )
    if job.check:
        return _check(environment, job, source, read, tuple(secrets))
    try:
        target = target_of(environment.provided, environment.machine)
    except ValueError:
        raise BuildJobFailedError(
            _FAILED, "this worker runs on a processor type that Sync is not published for"
        ) from None
    try:
        # The one build code (FR-081): the walk of the lock, the download step and the build process.
        built = build_source(
            source,
            target=target,
            provided=environment.provided.versions,
            setting=environment.setting,
            work=work,
            deadline=deadline,
            limits=environment.limits,
            ca_bundle=environment.ca_bundle,
            proxy=environment.proxy,
            uv=environment.uv,
            python=environment.python,
        )
    except LockError as error:
        raise BuildJobFailedError(error.code, str(error), library=error.library) from None
    except DownloadError as error:
        if error.detail:
            logger.warning("uv did not install the libraries", build_job_id=job.build_job_id, output=error.detail)
        raise BuildJobFailedError(
            error.code, str(error), library=error.library, version=error.version, address=error.address
        ) from None
    except BuildProcessError as error:
        library = error.details.get("library")
        raise BuildJobFailedError(
            error.code, str(error), library=library if isinstance(library, str) else None
        ) from None
    # The install gets a deadline of its own, in a compare-and-set on the state and the worker: a job
    # that the reconciler ended meanwhile raises BuildJobStateError here, and nothing is installed.
    projection.renew_build_deadline(
        job.build_job_id,
        worker_identity=environment.worker_identity,
        time_limit_seconds=environment.time_limit_seconds,
    )
    result, history_id = _install(environment, job, read, built.content, checksum=built.sha256, secrets=tuple(secrets))
    if result["status"] >= _FIRST_REFUSAL_STATUS:
        # The event that the install route writes for a refusal, with the build job (contracts/http-api.md).
        projection.record_audit(
            adapter_event(
                ADAPTER_INSTALL_REFUSED,
                actor=job.requested_by,
                operation=INSTALL_OPERATION,
                name=built.name,
                version=_normalized(built.version),
                sha256=built.sha256,
                outcome="rejected",
                cause=result["body"]["error"]["code"],
                build_job_id=job.build_job_id,
                created_at=environment.clock(),
            ),
            secrets=tuple(secrets),
        )
    logger.info(
        "adapter build job built",
        build_job_id=job.build_job_id,
        adapter=built.name,
        version=built.version,
        sha256=built.sha256,
        install_status=result["status"],
    )
    return projection.end_build_job(
        job.build_job_id,
        worker_identity=environment.worker_identity,
        state="built",
        sha256_hex=built.sha256,
        adapter_name=built.name,
        adapter_version=_normalized(built.version),
        history_id=history_id,
        install_result=result,
    )


@worker_claim_scope()
def run_build_job(
    build_job_id: str, environment: BuildEnvironment, *, secrets: list[str] | None = None
) -> BuildJob | None:
    """Take the build job, build its adapter file and install it. Return the job as it ended, or ``None``.

    ``None`` when the job does not exist or this worker cannot take it: it is not ``waiting``
    (another worker took it, or the reconciler ended it). ``secrets`` is the redaction registry of
    the flow run; the access values of the job are added to it before any program runs.
    """
    registry = secrets if secrets is not None else []
    projection = environment.projection
    try:
        job = projection.take_build_job(
            build_job_id,
            worker_identity=environment.worker_identity,
            proof=current_claim_proof(),
            time_limit_seconds=environment.time_limit_seconds,
        )
    except (BuildJobNotFoundError, BuildJobStateError) as error:
        logger.warning("adapter build job not taken", build_job_id=build_job_id, error=type(error).__name__)
        return None
    deadline = Deadline.after(environment.time_limit_seconds)
    # The job is taken: from here every failure ends it, a full or read-only scratch filesystem too,
    # so it never stays `building` until its deadline ends it as a lost worker.
    work: Path | None = None
    try:
        try:
            environment.scratch.mkdir(parents=True, exist_ok=True)
            work = Path(tempfile.mkdtemp(prefix="adapter-build-", dir=environment.scratch))
            return _build_and_install(environment, job, work, deadline, registry)
        except BuildJobFailedError as failure:
            logger.warning("adapter build job failed", build_job_id=build_job_id, cause=failure.code)
            return _end_failed(environment, job, failure)
        except BuildJobStateError as error:
            logger.warning("adapter build job was ended before its worker ended it", build_job_id=build_job_id)
            return error.job
        except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            # The class only: a message of an error can quote content of the source.
            logger.error(  # noqa: TRY400 - the class only, never a traceback that could quote the source
                "adapter build job failed", build_job_id=build_job_id, error=type(error).__name__
            )
            return _end_failed(environment, job, BuildJobFailedError(_FAILED, type(error).__name__))
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)


def run_worker_build_job(
    build_job_id: str,
    projection: ProductProjection,
    worker_identity: str,
    scratch: Path,
    *,
    secrets: list[str] | None = None,
    environ: Mapping[str, str] | None = None,
) -> BuildJob | None:
    """Run a build job as the worker of its flow run, with the settings of this worker. Return the ended job or ``None``.

    The settings of the worker are read before the job is taken. When one is not accepted (a
    setting of the adapter files or of the build, the build network settings and their netrc
    file, or the list of the adapter files of the image),
    the worker takes the job and ends it ``failed`` with ``adapter-build-worker-settings-invalid``
    at once, so the job does not wait until it ends ``adapter-build-not-taken``, which would hide
    the cause. The log of the worker names the variable, never its value. ``None`` as
    :func:`run_build_job`.
    """
    try:
        environment = worker_build_environment(projection, worker_identity, scratch, environ)
    except AdapterSettingsError as error:
        # The message of the error names the variable and the rule, never the value.
        return _fail_unconfigured(projection, build_job_id, worker_identity, detail=str(error))
    except (ImageAdaptersError, OSError, ValueError) as error:
        return _fail_unconfigured(projection, build_job_id, worker_identity, detail=type(error).__name__)
    return run_build_job(build_job_id, environment, secrets=secrets)


def _fail_unconfigured(
    projection: ProductProjection, build_job_id: str, worker_identity: str, *, detail: str
) -> BuildJob | None:
    """Take the job and end it ``failed`` with ``adapter-build-worker-settings-invalid``, or return ``None``."""
    try:
        job = projection.take_build_job(build_job_id, worker_identity=worker_identity, proof=new_claim_proof())
    except (BuildJobNotFoundError, BuildJobStateError) as error:
        logger.warning("adapter build job not taken", build_job_id=build_job_id, error=type(error).__name__)
        return None
    logger.error(
        "adapter build job cannot run with the settings of this worker", build_job_id=build_job_id, detail=detail
    )
    failure = BuildJobFailedError(_SETTINGS_INVALID, "a setting of this worker is not accepted")
    return _record_failure(projection, worker_identity, job, failure)


def worker_build_environment(
    projection: ProductProjection, worker_identity: str, scratch: Path, environ: Mapping[str, str] | None = None
) -> BuildEnvironment:
    """Return the build environment of this worker, from its settings and the Sync package.

    The build network is the environment of the worker, which the deployment sets (FR-068,
    FR-073a): the package indexes and the netrc file of their user names and passwords
    (:func:`~infrahub_sync.service.settings.build_package_indexes`), the proxy variables, and the
    certificates, the bundle that ``install_custom_ca_bundle`` named in ``SSL_CERT_FILE``: the public
    roots and those of ``INFRAHUB_SYNC_CA_CERTIFICATES``. The token of an adapter source comes from
    the Sync API, for this worker and each job (:func:`released_build_access`).

    Raises:
        AdapterSettingsError: a setting of the adapter files, of the build or of the build network
            holds a value that is not accepted, or the netrc file cannot be read.
    """
    env = os.environ if environ is None else environ
    setting = build_package_indexes(env)
    proxy = proxy_environment(env)
    bundle = env.get("SSL_CERT_FILE")
    source_max_bytes = adapter_source_max_bytes(env)
    ca_bundle = Path(bundle) if bundle else None
    return BuildEnvironment(
        projection=projection,
        worker_identity=worker_identity,
        provided=packaged_provided_libraries(),
        limits=ArchiveLimits(
            max_file_bytes=adapter_file_max_bytes(env),
            max_unpacked_bytes=adapter_unpacked_max_bytes(env),
            max_members=adapter_max_members(env),
        ),
        source_max_bytes=source_max_bytes,
        image_adapter_names=frozenset(file.name for file in image_adapter_files()),
        time_limit_seconds=build_timeout_seconds(env),
        scratch=scratch,
        ca_bundle=ca_bundle,
        setting=setting,
        proxy=proxy,
        access=partial(released_build_access, worker_identity=worker_identity),
        git_reader=git_source_reader(limits=source_archive_limits(source_max_bytes), ca_bundle=ca_bundle, proxy=proxy),
    )
