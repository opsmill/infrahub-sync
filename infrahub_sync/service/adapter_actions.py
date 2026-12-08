# pylint: disable=too-many-lines  # the install, activation and reads of the adapters, and the install of a source
"""The actions of the adapter routes (spec 031, contracts/http-api.md and contracts/adapter-file.md).

``adapter_routes`` mounts the routes; each route calls one method of ``AdapterActions``.
``adapter_models`` holds the answer models, which this module exports again.

Installing an adapter version selects code that later runs on a worker with the credentials of the
source and of the destination, so the install is the gate of that code. This module reads the
bytes and the metadata of a file. It never imports, runs or unpacks anything from it (FR-008).

Installs and activations require manage-adapters. Removing a kept version requires
delete-adapter-versions. The route checks access before reading a streamed file.

The order of the checks of an install of a prebuilt file (``POST /adapters/install/file``), each
of which refuses and stores nothing:

1. the size of the body, while the route reads it (``413 adapter-file-too-large``);
2. the reason, which must hold no secret of the process (``422 secret-parameter-refused``);
3. the archive rules and the limits on the unpacked size and on the members;
4. the declaration, then the reserved names (``422 adapter-name-reserved``, FR-020): ``infrahub`` and
   ``genericrestapi`` always, and the names of the list of the image unless the request gives the
   option ``allow_reserved_name`` (decision of 2026-12-01). With the option, the history entry, the
   event and the answer record ``reserved_name_override``; the option with a name that is not
   reserved changes nothing;
5. ``sync_versions`` against the version of this Sync;
6. the libraries, the modules, the members and the platform, against the libraries that Sync provides;
7. another checksum already recorded for the name and the version (``409 adapter-version-exists``).

``adapter_checks`` holds the checks 3 to 6, which the bootstrap step applies too. Then the file is
stored as an object (``503 object-store-unavailable`` records nothing), and one transaction of the
product store records the version, validates the configurations, writes the history entry, the
warning, the active version and the event ``adapter.installed``, and the automatic removal of the
versions that FR-058 no longer keeps, each with ``adapter.removed`` by ``sync:expiry``. With
``check``, nothing is stored (FR-055).

An install from a source archive (``POST /adapters/install/source``, FR-060, FR-062) runs the same
first two checks, with the limit of a source archive (``413 adapter-source-too-large``), then refuses
every install and every check in prebuilt-only mode (``INFRAHUB_SYNC_SOURCE_BUILDS=false``,
``422 adapter-source-builds-disabled``, FR-068a), then reads the archive as data with the rules of a source and the reserved names
(``adapter_files.source_archive``; a source archive never installs a reserved name). The Sync API
never builds: it stores the archive under its checksum, records a build job ``waiting`` and starts
the flow run of the job, whose worker builds and installs the file (``adapter_build_flow``). With
``check``, it validates the configurations with the declaration only, and stores no archive and no
job (FR-055). ``GET /adapter-builds/{build_job_id}`` reads a job.

An install from an adapter source (``POST /adapters/install/adapter-source``, FR-061) names the
adapter source, a tag or a commit and an optional directory, never a token or an address. The Sync
API refuses every install and every check in prebuilt-only mode, because a check reads the
repository over the network (FR-055, FR-068a), then records a ``waiting``
build job in one transaction that first takes the lock of the adapter source, as its deletion does,
and copies the address of the row (``404 adapter-source-not-found`` when there is none). The worker
reads the repository, applies the rules of a source and the reserved names (a reserved name only at
a tag of the OpsMill repository, FR-020), builds and installs. With ``check``, the job is recorded
with ``check = true``: its worker validates the configurations with the declaration only, and stores
no version, no file and no history entry (FR-055, third session of 2026-11-30).

An activation (``POST /adapters/{name}/activate``) reads no object and no address outside the
deployment (FR-056, SC-011): it checks the stored row against this Sync release, then one
transaction validates and makes the version active, with ``adapter.activated``.

Idempotency: an install and an activation take ``Idempotency-Key``. The receipt stores the answer
and a fingerprint of the request, so a repeat with the same key returns the stored answer, and the
same key with another request is refused. The fingerprint of an install of a file holds the option
``allow_reserved_name`` when it is given. A refusal releases the receipt.

Audit: each refusal writes ``adapter.install_refused`` or ``adapter.activation_refused`` with the
code of the refusal in ``cause``, and with the name, the version and the checksum once they are
known. No event, message or log line holds content of the file other than names and versions, and
no value of a setting.
"""

from __future__ import annotations

import os
import platform
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
from typing import TYPE_CHECKING, Any, Final
from uuid import uuid4

import structlog
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from infrahub_sync.account_roles import Permission
from infrahub_sync.adapter_files.archive import ArchiveLimits
from infrahub_sync.adapter_files.declaration import INFRAHUB_ADAPTER_NAME
from infrahub_sync.adapter_files.libraries import check_stored_libraries, packaged_provided_libraries, target_of
from infrahub_sync.adapter_files.names import image_adapter_files
from infrahub_sync.adapter_files.source_archive import (
    SOURCE_ARCHIVE_MAX_BYTES,
    SourceArchiveError,
    read_source_archive,
    source_archive_limits,
)
from infrahub_sync.execution import LiveSecretValues
from infrahub_sync.plan.canonical import canonical_json_bytes
from infrahub_sync.product_store import (
    NOT_TAKEN_CAUSE,
    AdapterFileStoreError,
    AdapterSourceNotFoundError,
    AdapterVersionExistsError,
    BuildJobStateError,
    InstallSource,
    MutationReceipt,
    NewBuildJob,
)
from infrahub_sync.product_store.adapter_installs import (
    EXPIRY_ACTOR,
    EXPIRY_REASON,
    AdapterVersionActiveError,
    AdapterVersionNotKeptError,
)
from infrahub_sync.product_store.adapter_versions import AdapterVersionNotFoundError
from infrahub_sync.product_store.models import normalized_adapter_version

from .adapter_checks import AdapterFileRefusedError, check_adapter_file, check_reserved_file_name, check_reserved_name
from .adapter_health import newer_image_versions
from .adapter_models import (
    ActiveAdapterVersionResource,
    AdapterActionAnswer,
    AdapterActionConfiguration,
    AdapterActionFinding,
    AdapterActionSummary,
    AdapterActionTarget,
    AdapterActionVersion,
    AdapterDetail,
    AdapterHistoryItem,
    AdapterHistoryPage,
    AdapterNotValidConfiguration,
    AdapterPage,
    AdapterResource,
    AdapterScheduleUse,
    AdapterSourceResource,
    AdapterVersionDetail,
    AdapterVersionResource,
    BuildJobAdapter,
    BuildJobResource,
)
from .adapter_removal import REMOVE_OPERATION, AdapterRemovals
from .events import (
    ADAPTER_ACTIVATED,
    ADAPTER_ACTIVATION_REFUSED,
    ADAPTER_INSTALL_REFUSED,
    ADAPTER_INSTALLED,
    ADAPTER_REMOVAL_REFUSED,
    ADAPTER_REMOVED,
    adapter_event,
)
from .orchestration import build_job_parameters
from .paging import InvalidCursorError, decode_cursor, encode_cursor, timestamp_cursor, timestamp_key
from .service import REASON_REFUSED_MESSAGE, ServiceAPIError, is_free_text
from .settings import (
    adapter_file_max_bytes,
    adapter_max_members,
    adapter_source_max_bytes,
    adapter_unpacked_max_bytes,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    from infrahub_sync.adapter_files.libraries import ProvidedLibraries
    from infrahub_sync.adapter_files.source_archive import AdapterSource
    from infrahub_sync.client.models import AdapterActivateRequest, AdapterSourceInstallRequest
    from infrahub_sync.product_store import (
        AdapterSource as StoredAdapterSource,
    )
    from infrahub_sync.product_store import (
        AdapterVersion,
        AdapterVersionChange,
        AuditEvent,
        BuildJob,
        NewAdapterVersion,
    )
    from infrahub_sync.product_store.adapter_installs import (
        AdapterAction,
        AdapterOverview,
        HistoryEntry,
    )

    from .auth import Principal
    from .paging import FilterValue, SortKey
    from .service import AccountAccess, RunService

logger = structlog.get_logger(__name__)

MANAGE_ADAPTERS: Final = Permission.MANAGE_ADAPTERS.value
INSTALL_OPERATION: Final = "adapter-install"
ACTIVATE_OPERATION: Final = "adapter-activate"

FORBIDDEN_MESSAGE = "this action requires the Adapter Manager role or an administrator"
_INSTALL_RESOURCE_KIND: Final = "adapter_install"
_ACTIVATION_RESOURCE_KIND: Final = "adapter_activation"
# The event of a caller without the permission, by the operation that it asked for.
_REFUSAL_EVENT_TYPES: Final = {
    INSTALL_OPERATION: ADAPTER_INSTALL_REFUSED,
    ACTIVATE_OPERATION: ADAPTER_ACTIVATION_REFUSED,
    REMOVE_OPERATION: ADAPTER_REMOVAL_REFUSED,
}
_CHANGED_STATUS: Final = 201
_UNCHANGED_STATUS: Final = 200
_ORIGIN_TEXTS: Final = {"image": "from the Sync image", "api": "installed through the Sync API"}
_IDEMPOTENCY_CONFLICT_MESSAGE = "Idempotency-Key was already used by this actor for different content"
_IN_PROGRESS_MESSAGE = "the matching request is still being processed"
_NOT_FOUND_MESSAGE = "no adapter version has this name and this version"
_ADAPTER_NOT_FOUND_MESSAGE = "no adapter has this name"
_FILE_BYTES_MESSAGE = "the adapter file is larger than the limit of {maximum} bytes for one file"
_EXISTS_MESSAGE = (
    "the adapter {name!r} already has a version {version!r} with another checksum; an adapter version does "
    "not change, so give the file another version"
)
_OBJECT_STORE_MESSAGE = "the adapter file could not be stored, and nothing was recorded; send the request again"
_NOT_KEPT_MESSAGE = (
    "the file of the version {version!r} of the adapter {name!r} was removed; an install of the same version "
    "stores it again"
)
_ACTIVE_MESSAGE = "the version {version!r} is the active version of the adapter {name!r} already; nothing changed"
_CANNOT_RUN_MESSAGE = (
    "the version {version!r} of the adapter {name!r} cannot run under this Sync release; `details.findings` "
    "lists each cause, and nothing changed"
)
_SYNC_VERSION_FINDING = "the adapter version does not support the version {sync_version} of this Sync release"
_LIBRARY_CAUSES: Final = frozenset({"adapter-library-version", "adapter-library-provided", "adapter-library-missing"})
_ACCEPTED_STATUS: Final = 202
_SOURCE_BYTES_MESSAGE = "the source archive is larger than the limit of {maximum} bytes for one source archive"
BUILDS_DISABLED_CODE: Final = "adapter-source-builds-disabled"
BUILDS_DISABLED_MESSAGE: Final = (
    "building from source is turned off on this deployment (INFRAHUB_SYNC_SOURCE_BUILDS is false), so it "
    "accepts no source archive and no adapter source, a check included; build the prebuilt adapter file with "
    "`infrahub-sync adapters build` on a computer with network, and install it with "
    "`POST /api/adapters/install/file` (`infrahub-sync adapters install --file`)"
)
_ARCHIVE_STORE_MESSAGE = "the source archive could not be stored, and nothing was recorded; send the request again"
_ORCHESTRATION_MESSAGE = (
    "the orchestrator did not confirm the flow run of the build job, so the job ended {cause} and no worker "
    "builds it; send the request again ({error})"
)
_BUILD_NOT_FOUND_MESSAGE = "no build job has this identifier"
_SOURCE_NOT_FOUND_MESSAGE = "no adapter source has the name {name!r}; `infrahub-sync adapters sources list` lists them"
_BUILD_KEY_PREFIX: Final = "adapter-build:"


@dataclass(frozen=True)
class AdapterRegistrationSettings:
    """What an install checks a file against. The Sync API reads it once, when it starts.

    ``limits`` are the three limits of the deployment. ``provided`` holds the libraries and the
    version of this Sync, and ``machine`` is the processor type of the Sync API process.
    ``image_adapter_names`` are the names of the list that the image build wrote, which an install
    reserves (FR-020). ``source_max_bytes`` is the limit of one source archive
    (``INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES``).
    """

    limits: ArchiveLimits
    provided: ProvidedLibraries
    machine: str
    image_adapter_names: frozenset[str] = frozenset()
    source_max_bytes: int = SOURCE_ARCHIVE_MAX_BYTES


def process_adapter_settings(environ: Mapping[str, str] | None = None) -> AdapterRegistrationSettings:
    """Return the install settings of this Sync API process, from its environment and the Sync package.

    Raises:
        AdapterSettingsError: a variable of the adapter files holds a value that is not accepted.
        ValueError: a list of the Sync package or of the image does not have the shape that Sync reads.
        OSError: the list of the image exists but cannot be read.
    """
    env = os.environ if environ is None else environ
    return AdapterRegistrationSettings(
        limits=ArchiveLimits(
            max_file_bytes=adapter_file_max_bytes(env),
            max_unpacked_bytes=adapter_unpacked_max_bytes(env),
            max_members=adapter_max_members(env),
        ),
        provided=packaged_provided_libraries(),
        machine=platform.machine(),
        image_adapter_names=frozenset(file.name for file in image_adapter_files()),
        source_max_bytes=adapter_source_max_bytes(env),
    )


@dataclass(frozen=True)
class _Subject:
    """What a refusal knows of the file so far: nothing, its checksum, or also its name and version."""

    checksum: str | None = None
    name: str | None = None
    version: str | None = None


@dataclass(frozen=True)
class _Mutation:
    """One install or activation request: who sent it, what it asks, and its idempotency key."""

    principal: Principal
    operation: str
    resource_kind: str
    fingerprint: str
    key_digest: str
    reason: str


@dataclass(frozen=True)
class SourceAccepted:
    """A source install that passed every check: its stored job, and the receipt that waits for its answer."""

    receipt_id: str
    job: BuildJob


class AdapterActions:
    """The actions of the adapter routes, over the product store of a ``RunService``.

    ``source_builds`` is the value of ``INFRAHUB_SYNC_SOURCE_BUILDS`` that the Sync API read when it
    started: ``False`` is prebuilt-only mode, which refuses every install from a source, a check
    included (FR-068a).
    """

    def __init__(
        self,
        service: RunService,
        settings: AdapterRegistrationSettings,
        *,
        source_builds: bool = True,
        prebuilt_installs: bool = True,
    ) -> None:
        self._service = service
        self._settings = settings
        self._source_builds = source_builds
        self._prebuilt_installs = prebuilt_installs

    def require_prebuilt_installs(self, principal: Principal) -> None:
        """Reject a prebuilt upload before reading the body when the deployment disables it."""
        if not self._prebuilt_installs:
            raise self._refusal(
                principal,
                INSTALL_OPERATION,
                _Subject(),
                422,
                "adapter-prebuilt-installs-disabled",
                "Installing a prebuilt adapter file is disabled on this deployment.",
            )

    @property
    def max_file_bytes(self) -> int:
        """The largest body, in bytes, that the install route of a prebuilt file reads."""
        return self._settings.limits.max_file_bytes

    @property
    def max_source_bytes(self) -> int:
        """The largest body, in bytes, that the install route of a source archive reads."""
        return self._settings.source_max_bytes

    @property
    def _access(self) -> AccountAccess:
        return self._service.accounts

    @property
    def _secrets(self) -> tuple[str, ...]:
        """Return the secrets of the process, to redact what the store and an answer hold."""
        secrets = self._access.secrets
        return secrets.fixed if isinstance(secrets, LiveSecretValues) else tuple(secrets)

    # ------------------------------------------------------------------
    # Rights
    # ------------------------------------------------------------------

    def require_permission(self, principal: Principal, operation: str) -> None:
        """Check installation and activation rights, or the separate right to delete a version.

        Raises:
            ServiceAPIError: ``403 forbidden``.
        """
        permission = Permission.DELETE_ADAPTER_VERSIONS if operation == REMOVE_OPERATION else Permission.MANAGE_ADAPTERS
        if permission in principal.permissions:
            return
        self._record_refusal(principal, operation, _Subject(), outcome="refused-authorization", cause=permission.value)
        message = (
            "removing an adapter version requires an administrator"
            if permission == Permission.DELETE_ADAPTER_VERSIONS
            else FORBIDDEN_MESSAGE
        )
        raise ServiceAPIError(403, "forbidden", message, details={"permission": permission.value})

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def list_adapters(self, *, name: str | None, limit: int, cursor: str | None) -> AdapterPage:
        """Return one page of adapters, one item for each adapter that has a version, by name.

        Raises:
            InvalidCursorError: ``cursor`` does not decode or was issued for other filters.
        """
        filters: dict[str, FilterValue] = {"list": "adapters-by-name", "name": name}
        after = None if cursor is None else _adapter_name(decode_cursor(cursor, filters))
        page = self._access.projection.list_adapter_overviews(name=name, after=after, limit=limit)
        last = page.items[-1] if page.has_more and page.items else None
        return AdapterPage(
            items=[self._adapter(item) for item in page.items],
            next_cursor=None if last is None else encode_cursor((last.name,), filters),
        )

    def read_adapter(self, name: str) -> AdapterDetail:
        """Return one adapter, with each of its versions and the configurations that are not valid.

        Raises:
            ServiceAPIError: ``404 adapter-not-found`` when the adapter has no version.
        """
        projection = self._access.projection
        overview = projection.read_adapter_overview(name)
        if overview is None:
            raise ServiceAPIError(404, "adapter-not-found", _ADAPTER_NOT_FOUND_MESSAGE)
        active = None if overview.active is None else overview.active.adapter_version
        return AdapterDetail(
            **self._adapter(overview).model_dump(),
            versions=[self._resource(version, active) for version in overview.versions],
            configurations_not_valid=[
                AdapterNotValidConfiguration(
                    config_id=item.config_id, name=item.name, registry_version=item.registry_version
                )
                for item in projection.read_not_valid_configurations(name)
            ],
        )

    def read_version(self, name: str, version: str) -> AdapterVersionDetail:
        """Return one adapter version in any state, with the declaration of its file.

        Raises:
            ServiceAPIError: ``404 adapter-version-not-found``.
        """
        found = self._access.projection.read_adapter_version(name, version)
        if found is None:
            raise ServiceAPIError(404, "adapter-version-not-found", _NOT_FOUND_MESSAGE)
        return AdapterVersionDetail(**self.resource(found).model_dump(), declaration=found.declaration)

    def read_history(self, name: str, *, limit: int, cursor: str | None) -> AdapterHistoryPage:
        """Return one page of the history of an adapter, newest first (FR-059).

        An adapter with no entry answers an empty page.

        Raises:
            InvalidCursorError: ``cursor`` does not decode or was issued for other filters.
        """
        filters: dict[str, FilterValue] = {"list": "adapter-history", "name": name}
        after = None if cursor is None else timestamp_key(decode_cursor(cursor, filters))
        page = self._access.projection.read_adapter_history(name, after=after, limit=limit)
        last = page.items[-1] if page.has_more and page.items else None
        return AdapterHistoryPage(
            items=[_history_item(entry) for entry in page.items],
            next_cursor=None if last is None else timestamp_cursor(last.recorded_at, last.history_id, filters),
        )

    def resource(self, version: AdapterVersion) -> AdapterVersionResource:
        """Return the answer of the routes for one adapter version, with whether it is active."""
        active = self._access.projection.read_active_version(version.adapter_name)
        return self._resource(version, None if active is None else active.adapter_version)

    def _resource(self, version: AdapterVersion, active_version: str | None) -> AdapterVersionResource:
        return AdapterVersionResource(
            name=version.adapter_name,
            version=version.adapter_version,
            state=version.state,
            kept=version.state == "registered",
            active=version.adapter_version == active_version,
            origin=version.origin,
            sha256=version.sha256,
            size_bytes=version.size_bytes,
            python_tag=version.python_tag,
            platform=version.platform,
            sync_versions=version.sync_versions,
            supports_this_sync_version=version.supports_sync_version(self._settings.provided.sync_version),
            registered_by=version.registered_by,
            registered_at=version.registered_at,
        )

    def _adapter(self, overview: AdapterOverview) -> AdapterResource:
        sync_version = self._settings.provided.sync_version
        rows = {version.adapter_version: version for version in overview.versions}
        active_row = None if overview.active is None else rows.get(overview.active.adapter_version)
        active = None
        if active_row is not None:
            entry = overview.active_entry
            active = ActiveAdapterVersionResource(
                version=active_row.adapter_version,
                sha256=active_row.sha256,
                origin=active_row.origin,
                origin_text=_ORIGIN_TEXTS[active_row.origin],
                source=None if entry is None else _source(entry.source_kind, entry.source),
                supports_this_sync_version=active_row.supports_sync_version(sync_version),
                activated_by=None if entry is None else entry.actor,
                activated_at=None if entry is None else entry.recorded_at,
                reserved_name_override=entry is not None and entry.reserved_name_override,
            )
        kept = [version for version in overview.versions if version.state == "registered"]
        newer = () if active_row is None else newer_image_versions(kept, active_row.adapter_version)
        return AdapterResource(
            name=overview.name,
            active=active,
            kept_versions=[version.adapter_version for version in kept],
            newer_maintained_version=newer[-1] if newer else None,
            configurations=overview.configurations,
        )

    # ------------------------------------------------------------------
    # Install of a prebuilt file
    # ------------------------------------------------------------------

    def body_too_large(self, principal: Principal) -> ServiceAPIError:
        """Record that a request body passed the file limit, and return the refusal ``413 adapter-file-too-large``.

        The route calls it as soon as the body passes the limit, so the file has no checksum yet.
        """
        maximum = self.max_file_bytes
        return self._refusal(
            principal,
            INSTALL_OPERATION,
            _Subject(),
            413,
            "adapter-file-too-large",
            _FILE_BYTES_MESSAGE.format(maximum=maximum),
            details={"limit": "file-bytes", "maximum": maximum},
        )

    def install_file(  # pylint: disable=too-many-locals,too-many-arguments
        self,
        principal: Principal,
        data: bytes,
        *,
        reason: str,
        check: bool,
        idempotency_key: str,
        allow_reserved_name: bool = False,
    ) -> tuple[int, dict[str, Any]]:
        """Install the prebuilt adapter file ``data`` and make it active, or check it (FR-013, FR-053, FR-055).

        The answer is ``201`` when a new version became active or a removed version was stored
        again, and ``200`` when the version is known with the same checksum, and for ``check``.
        ``allow_reserved_name`` accepts a name of the list of the image (decision of 2026-12-01):
        the history entry, the event and the answer then record ``reserved_name_override``.

        Raises:
            ServiceAPIError: ``422 secret-parameter-refused``, ``422`` with a code of
                contracts/adapter-file.md, ``409 adapter-version-exists``,
                ``503 object-store-unavailable``, or a refusal of the key. The refusal is
                recorded and nothing is stored.
        """
        checksum = sha256(data).hexdigest()
        self._require_free_reason(principal, INSTALL_OPERATION, _Subject(checksum), reason)
        request: dict[str, object] = {
            "operation": INSTALL_OPERATION,
            "sha256": checksum,
            "reason": reason,
            "check": check,
        }
        if allow_reserved_name:
            # Only when given, so that the fingerprint of a request without the option does not change.
            request["allow_reserved_name"] = True
        mutation = _Mutation(
            principal=principal,
            operation=INSTALL_OPERATION,
            resource_kind=_INSTALL_RESOURCE_KIND,
            fingerprint=_fingerprint(request),
            key_digest=sha256(idempotency_key.encode()).hexdigest(),
            reason=reason,
        )
        replayed = self._replayed(mutation)
        if replayed is not None:
            return replayed
        new = self._checked(principal, data, checksum, allow_reserved_name=allow_reserved_name)
        override = allow_reserved_name and new.adapter_name in self._settings.image_adapter_names
        subject = _Subject(checksum, new.adapter_name, new.adapter_version)
        projection = self._access.projection
        recorded = projection.read_adapter_version(new.adapter_name, new.adapter_version)
        if recorded is not None and recorded.sha256 != checksum:
            # Refused before the object is stored, so a refused file leaves nothing.
            raise self._exists(principal, subject)
        receipt_id = self._claim(mutation, f"{new.adapter_name}@{new.adapter_version}")
        now = self._access.now()
        try:
            if not check:
                projection.put_adapter_file(new.adapter_name, new.adapter_version, data)
            action = projection.install_adapter_version(
                new,
                actor=principal.actor,
                reason=reason,
                source=InstallSource(kind="file", reserved_name_override=override),
                secrets=self._secrets,
                check=check,
                now=now,
                event_for=_action_event(ADAPTER_INSTALLED, INSTALL_OPERATION, principal, reason, now),
                expired_event_for=_expired_event(INSTALL_OPERATION, now),
            )
        except AdapterFileStoreError:
            projection.release_mutation(receipt_id, secrets=self._secrets)
            logger.warning(
                "adapter file not stored", adapter=new.adapter_name, version=new.adapter_version, sha256=checksum
            )
            raise ServiceAPIError(503, "object-store-unavailable", _OBJECT_STORE_MESSAGE) from None
        except AdapterVersionExistsError:
            # Another request recorded another checksum for the key since the read above.
            projection.release_mutation(receipt_id, secrets=self._secrets)
            raise self._exists(principal, subject) from None
        except Exception:
            projection.release_mutation(receipt_id, secrets=self._secrets)
            raise
        changed = not check and action.outcome in {"registered", "restored"}
        status = _CHANGED_STATUS if changed else _UNCHANGED_STATUS
        logger.info(
            "adapter install answered",
            adapter=new.adapter_name,
            version=new.adapter_version,
            sha256=checksum,
            outcome=action.outcome,
            check=check,
            invalid_configurations=len(action.configurations_not_valid),
            reserved_name_override=override,
        )
        if override:
            logger.warning(
                "adapter file accepted under a reserved name with the option allow_reserved_name",
                adapter=new.adapter_name,
                version=new.adapter_version,
                sha256=checksum,
                check=check,
            )
        return self._complete(receipt_id, status, _answer(action, libraries_checked=True))

    # ------------------------------------------------------------------
    # Install from a source archive, and the build jobs
    # ------------------------------------------------------------------

    def source_too_large(self, principal: Principal) -> ServiceAPIError:
        """Record that a body passed the limit of a source archive, and return ``413 adapter-source-too-large``."""
        maximum = self.max_source_bytes
        return self._refusal(
            principal,
            INSTALL_OPERATION,
            _Subject(),
            413,
            "adapter-source-too-large",
            _SOURCE_BYTES_MESSAGE.format(maximum=maximum),
            details={"limit": "file-bytes", "maximum": maximum},
        )

    def accept_source(
        self, principal: Principal, data: bytes, *, reason: str, check: bool, idempotency_key: str
    ) -> SourceAccepted | tuple[int, dict[str, Any]]:
        """Check a source archive and store it with a ``waiting`` build job, or answer a check (FR-055, FR-060).

        Returns the stored answer of a repeat with the same key, the answer of a check (``200``,
        ``libraries_checked`` false, no checksum, nothing stored), or the accepted source, whose
        flow run :meth:`start_build` starts. The Sync API never builds (FR-062).

        Raises:
            ServiceAPIError: ``422 secret-parameter-refused``, ``422 adapter-source-builds-disabled``
                in prebuilt-only mode, a check included (FR-068a),
                ``422`` with a code of a source archive or ``adapter-name-reserved``,
                ``503 object-store-unavailable``, or a refusal of the key. The refusal is recorded
                and nothing is stored.
        """
        checksum = sha256(data).hexdigest()
        self._require_free_reason(principal, INSTALL_OPERATION, _Subject(checksum), reason)
        mutation = _Mutation(
            principal=principal,
            operation=INSTALL_OPERATION,
            resource_kind=_INSTALL_RESOURCE_KIND,
            fingerprint=_fingerprint(
                {
                    "operation": INSTALL_OPERATION,
                    "source": "archive",
                    "sha256": checksum,
                    "reason": reason,
                    "check": check,
                }
            ),
            key_digest=sha256(idempotency_key.encode()).hexdigest(),
            reason=reason,
        )
        replayed = self._replayed(mutation)
        if replayed is not None:
            return replayed
        # Prebuilt-only mode refuses a check too, before a byte of the archive is read (FR-068a).
        if not self._source_builds:
            raise self._refusal(
                principal, INSTALL_OPERATION, _Subject(checksum), 422, BUILDS_DISABLED_CODE, BUILDS_DISABLED_MESSAGE
            )
        source, version = self._read_source(principal, data, checksum)
        name = source.declaration.name
        receipt_id = self._claim(mutation, f"archive:{checksum}")
        projection = self._access.projection
        try:
            if check:
                action = projection.check_adapter_declaration(
                    name,
                    version,
                    source.declaration,
                    source=InstallSource(kind="archive", details={"sha256": checksum}),
                    secrets=self._secrets,
                )
                logger.info(
                    "adapter source check answered",
                    adapter=name,
                    version=version,
                    archive_sha256=checksum,
                    invalid_configurations=len(action.configurations_not_valid),
                )
                return self._complete(receipt_id, _UNCHANGED_STATUS, _answer(action, libraries_checked=False))
            projection.put_source_archive(data)
            job = projection.create_build_job(
                NewBuildJob(
                    build_job_id=f"build-{uuid4().hex}",
                    source_kind="archive",
                    reason=reason,
                    requested_by=principal.actor,
                    archive_sha256=checksum,
                    adapter_name=name,
                    adapter_version=version,
                ),
                now=self._access.now(),
            )
        except AdapterFileStoreError:
            projection.release_mutation(receipt_id, secrets=self._secrets)
            logger.warning("adapter source archive not stored", adapter=name, version=version, archive_sha256=checksum)
            raise ServiceAPIError(503, "object-store-unavailable", _ARCHIVE_STORE_MESSAGE) from None
        except Exception:
            projection.release_mutation(receipt_id, secrets=self._secrets)
            raise
        return SourceAccepted(receipt_id=receipt_id, job=job)

    def accept_adapter_source(
        self, principal: Principal, body: AdapterSourceInstallRequest, *, idempotency_key: str
    ) -> SourceAccepted | tuple[int, dict[str, Any]]:
        """Record a ``waiting`` build job of an adapter source, for an install or for ``check`` (FR-055, FR-061).

        Returns the stored answer of a repeat with the same key, or the accepted job, whose flow run
        :meth:`start_build` starts. The Sync API reads no repository and never builds (FR-062): the
        worker of the job reads it, and ends the job ``failed`` with ``adapter-name-reserved``, or
        with the code of a rule of a source, when the files break one.

        Raises:
            ServiceAPIError: ``422 secret-parameter-refused``, ``422 adapter-source-builds-disabled``
                in prebuilt-only mode, a check included, because a check reads the repository
                (FR-055, FR-068a),
                ``404 adapter-source-not-found``, or a refusal of the key. The refusal is recorded
                and nothing is stored.
        """
        for text in (body.reason, body.reference, body.directory or ""):
            self._require_free_reason(principal, INSTALL_OPERATION, _Subject(), text)
        mutation = _Mutation(
            principal=principal,
            operation=INSTALL_OPERATION,
            resource_kind=_INSTALL_RESOURCE_KIND,
            fingerprint=_fingerprint(
                {
                    "operation": INSTALL_OPERATION,
                    "source": "adapter-source",
                    "adapter_source": body.adapter_source,
                    "reference": body.reference,
                    "directory": body.directory,
                    "reason": body.reason,
                    "check": body.check,
                }
            ),
            key_digest=sha256(idempotency_key.encode()).hexdigest(),
            reason=body.reason,
        )
        replayed = self._replayed(mutation)
        if replayed is not None:
            return replayed
        # Prebuilt-only mode refuses a check too: it reads the repository over the network (FR-055, FR-068a).
        if not self._source_builds:
            raise self._refusal(
                principal, INSTALL_OPERATION, _Subject(), 422, BUILDS_DISABLED_CODE, BUILDS_DISABLED_MESSAGE
            )
        projection = self._access.projection
        receipt_id = self._claim(mutation, f"adapter-source:{body.adapter_source}")

        def job_for(source: StoredAdapterSource) -> NewBuildJob:
            # Built inside the lock of the adapter source: the job copies the address of the row.
            return NewBuildJob(
                build_job_id=f"build-{uuid4().hex}",
                source_kind="adapter-source",
                reason=body.reason,
                requested_by=principal.actor,
                adapter_source_name=source.name,
                adapter_source_address=source.address,
                git_reference=body.reference,
                directory=body.directory,
                check=body.check,
            )

        try:
            job = projection.create_adapter_source_build_job(body.adapter_source, job_for, now=self._access.now())
        except AdapterSourceNotFoundError:
            projection.release_mutation(receipt_id, secrets=self._secrets)
            raise self._refusal(
                principal,
                INSTALL_OPERATION,
                _Subject(),
                404,
                "adapter-source-not-found",
                _SOURCE_NOT_FOUND_MESSAGE.format(name=body.adapter_source),
                details={"name": body.adapter_source},
            ) from None
        except Exception:
            projection.release_mutation(receipt_id, secrets=self._secrets)
            raise
        logger.info(
            "adapter source build job recorded",
            build_job_id=job.build_job_id,
            adapter_source=job.adapter_source_name,
            reference=job.git_reference,
            directory=job.directory,
            check=job.check,
        )
        return SourceAccepted(receipt_id=receipt_id, job=job)

    async def start_build(self, accepted: SourceAccepted) -> tuple[int, dict[str, Any]]:
        """Start the flow run of an accepted build job, and answer ``202`` with the job (FR-062).

        The flow run carries ``build_job_id`` only; its idempotency key comes from the job, so a
        repeat creates no second flow run.

        Raises:
            ServiceAPIError: ``503 orchestration-unavailable`` when the orchestrator did not
                confirm the flow run. The job then ends ``failed`` with ``adapter-build-not-taken``
                and the receipt is released, so a request sent again makes a new job, and the
                first one never runs beside it. When a worker took the job meanwhile, its flow run
                exists: the answer is ``202`` with the job, and the receipt keeps it.
        """
        job = accepted.job
        key = sha256(f"{_BUILD_KEY_PREFIX}{job.build_job_id}".encode()).hexdigest()
        try:
            submission = await self._service.submit_flow_run(
                build_job_parameters(job.build_job_id), idempotency_key=key
            )
        # The orchestrator boundary, translated: the answer keeps the class of the error only.
        except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            if await run_in_threadpool(self._abandon, accepted):
                message = _ORCHESTRATION_MESSAGE.format(cause=NOT_TAKEN_CAUSE, error=type(error).__name__)
                raise ServiceAPIError(503, "orchestration-unavailable", message) from None
            # A worker took the job, so the orchestrator did create its flow run: the job is accepted.
            return await run_in_threadpool(self._complete_job, accepted)
        logger.info(
            "adapter build job started",
            build_job_id=job.build_job_id,
            adapter=job.adapter_name,
            version=job.adapter_version,
            archive_sha256=job.archive_sha256,
            flow_run_id=submission.flow_run_id,
        )
        return await run_in_threadpool(self._complete_job, accepted)

    def _abandon(self, accepted: SourceAccepted) -> bool:
        """End the job that no flow run will carry, release the receipt of its request, and return ``True``.

        Returns ``False``, and changes nothing, when a worker took the job meanwhile: the
        orchestrator did create its flow run although it did not confirm it.
        """
        projection = self._access.projection
        try:
            projection.end_waiting_build_job(accepted.job.build_job_id, now=self._access.now())
        except BuildJobStateError:
            logger.warning(
                "adapter build job taken although its flow run was not confirmed",
                build_job_id=accepted.job.build_job_id,
            )
            return False
        projection.release_mutation(accepted.receipt_id, secrets=self._secrets)
        logger.warning("adapter build job not started", build_job_id=accepted.job.build_job_id)
        return True

    def _complete_job(self, accepted: SourceAccepted) -> tuple[int, dict[str, Any]]:
        """Store and return the answer ``202`` of an accepted source: the job as it is now."""
        projection = self._access.projection
        job = projection.read_build_job(accepted.job.build_job_id) or accepted.job
        completed = projection.complete_mutation(
            accepted.receipt_id,
            response_status=_ACCEPTED_STATUS,
            response_body=build_job_resource(job).model_dump(mode="json"),
            flow_run_id=None,
            secrets=self._secrets,
        )
        assert completed.response_status is not None
        assert completed.response_body is not None
        return completed.response_status, completed.response_body

    def read_build_job(self, build_job_id: str) -> BuildJobResource:
        """Return one build job, for any signed-in account (FR-062).

        Raises:
            ServiceAPIError: ``404 adapter-build-not-found``.
        """
        job = self._access.projection.read_build_job(build_job_id)
        if job is None:
            raise ServiceAPIError(404, "adapter-build-not-found", _BUILD_NOT_FOUND_MESSAGE)
        return build_job_resource(job)

    def _read_source(self, principal: Principal, data: bytes, checksum: str) -> tuple[AdapterSource, str]:
        """Read the archive as data with the rules of a source and the reserved names; return it and its version.

        Raises:
            ServiceAPIError: ``422`` with the code of the first rule that the archive breaks, or
                ``adapter-name-reserved``. The refusal is recorded.
        """
        settings = self._settings
        try:
            source = read_source_archive(
                data,
                limits=source_archive_limits(settings.source_max_bytes),
                provided=settings.provided.versions,
                # A source archive never installs a reserved name (FR-020); T163 admits an OpsMill release tag.
                reserved=partial(check_reserved_name, image_names=settings.image_adapter_names),
            )
        except SourceArchiveError as error:
            raise self._refusal(
                principal, INSTALL_OPERATION, _Subject(checksum), 422, error.code, str(error), details=error.details
            ) from None
        except AdapterFileRefusedError as error:
            raise self._refusal(
                principal,
                INSTALL_OPERATION,
                _Subject(checksum, error.name, error.version),
                422,
                error.code,
                str(error),
                details=error.details,
            ) from None
        name = source.declaration.name
        try:
            version = normalized_adapter_version(source.declaration.version)
        except ValueError:
            raise self._refusal(
                principal,
                INSTALL_OPERATION,
                _Subject(checksum, name),
                422,
                "adapter-source-invalid",
                "the declaration states a version that an adapter version cannot record",
                details={"field": "infrahub-sync-adapter.json"},
            ) from None
        return source, version

    # ------------------------------------------------------------------
    # Activation
    # ------------------------------------------------------------------

    def activate(
        self, principal: Principal, name: str, body: AdapterActivateRequest, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Make a kept version of an adapter active, or check it (FR-055, FR-056). No object is read.

        Raises:
            ServiceAPIError: ``422 secret-parameter-refused``, ``404 adapter-version-not-found``,
                ``409 adapter-version-not-kept``, ``409 adapter-version-active``, ``422`` with the
                cause of a version that cannot run under this Sync release, or a refusal of the
                key. The refusal is recorded and nothing changed.
        """
        version = _normalized(body.version)
        subject = _Subject(None, name, version)
        self._require_free_reason(principal, ACTIVATE_OPERATION, subject, body.reason)
        if version is None:
            raise self._refusal(
                principal, ACTIVATE_OPERATION, _Subject(), 404, "adapter-version-not-found", _NOT_FOUND_MESSAGE
            )
        mutation = _Mutation(
            principal=principal,
            operation=ACTIVATE_OPERATION,
            resource_kind=_ACTIVATION_RESOURCE_KIND,
            fingerprint=_fingerprint(
                {
                    "operation": ACTIVATE_OPERATION,
                    "name": name,
                    "version": version,
                    "reason": body.reason,
                    "check": body.check,
                }
            ),
            key_digest=sha256(idempotency_key.encode()).hexdigest(),
            reason=body.reason,
        )
        replayed = self._replayed(mutation)
        if replayed is not None:
            return replayed
        projection = self._access.projection
        row = projection.read_adapter_version(name, version)
        if row is None:
            raise self._refusal(
                principal, ACTIVATE_OPERATION, subject, 404, "adapter-version-not-found", _NOT_FOUND_MESSAGE
            )
        subject = _Subject(row.sha256, name, version)
        if row.state != "registered":
            message = _NOT_KEPT_MESSAGE.format(name=name, version=version)
            raise self._refusal(principal, ACTIVATE_OPERATION, subject, 409, "adapter-version-not-kept", message)
        # The row of a version never changes, so this check holds in the transaction (FR-056).
        findings = self._run_findings(row)
        if findings:
            message = _CANNOT_RUN_MESSAGE.format(name=name, version=version)
            raise self._refusal(
                principal,
                ACTIVATE_OPERATION,
                subject,
                422,
                findings[0]["code"],
                message,
                details={"findings": findings},
            )
        receipt_id = self._claim(mutation, f"{name}@{version}")
        now = self._access.now()
        try:
            action = projection.activate_adapter_version(
                name,
                version,
                actor=principal.actor,
                reason=body.reason,
                secrets=self._secrets,
                check=body.check,
                now=now,
                event_for=_action_event(ADAPTER_ACTIVATED, ACTIVATE_OPERATION, principal, body.reason, now),
                expired_event_for=_expired_event(ACTIVATE_OPERATION, now),
            )
        except AdapterVersionNotFoundError:
            projection.release_mutation(receipt_id, secrets=self._secrets)
            raise self._refusal(
                principal, ACTIVATE_OPERATION, subject, 404, "adapter-version-not-found", _NOT_FOUND_MESSAGE
            ) from None
        except AdapterVersionNotKeptError:
            projection.release_mutation(receipt_id, secrets=self._secrets)
            message = _NOT_KEPT_MESSAGE.format(name=name, version=version)
            raise self._refusal(
                principal, ACTIVATE_OPERATION, subject, 409, "adapter-version-not-kept", message
            ) from None
        except AdapterVersionActiveError:
            projection.release_mutation(receipt_id, secrets=self._secrets)
            message = _ACTIVE_MESSAGE.format(name=name, version=version)
            raise self._refusal(
                principal, ACTIVATE_OPERATION, subject, 409, "adapter-version-active", message
            ) from None
        except Exception:
            projection.release_mutation(receipt_id, secrets=self._secrets)
            raise
        logger.info(
            "adapter activation answered",
            adapter=name,
            version=version,
            sha256=row.sha256,
            check=body.check,
            invalid_configurations=len(action.configurations_not_valid),
        )
        return self._complete(receipt_id, _UNCHANGED_STATUS, _answer(action, libraries_checked=True))

    def _run_findings(self, version: AdapterVersion) -> list[dict[str, str]]:
        """Return why a version cannot run under this Sync release, from its stored row only.

        The checks of the loading step on ``sync_versions`` and on the libraries, against the
        libraries that this Sync provides for the processor type of the Sync API.
        """
        provided = self._settings.provided
        findings: list[dict[str, str]] = []
        if not version.supports_sync_version(provided.sync_version):
            findings.append(
                {
                    "code": "adapter-sync-version-unsupported",
                    "message": _SYNC_VERSION_FINDING.format(sync_version=provided.sync_version),
                }
            )
        try:
            target = target_of(provided, self._settings.machine)
        except ValueError:
            # Not a processor type that the Sync image is published for: the libraries cannot be judged here.
            return findings
        for finding in check_stored_libraries(version.libraries, provided, target):
            code = finding.code if finding.code in _LIBRARY_CAUSES else "adapter-library-version"
            findings.append({"code": code, "message": finding.message})
        return findings

    # ------------------------------------------------------------------
    # Removal
    # ------------------------------------------------------------------

    def remove(
        self, principal: Principal, name: str, version: str, reason: str, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Remove one kept adapter version that is not active, and answer its resource (``adapter_removal``).

        Raises:
            ServiceAPIError: a refusal of the request; see :meth:`AdapterRemovals.remove`.
        """
        removals = AdapterRemovals(self._access, resource=self.resource, secrets=self._secrets)
        return removals.remove(principal, name, version, reason, idempotency_key)

    # ------------------------------------------------------------------
    # Shared steps
    # ------------------------------------------------------------------

    def _require_free_reason(self, principal: Principal, operation: str, subject: _Subject, reason: str) -> None:
        """Refuse a reason that holds a secret of the process (``422 secret-parameter-refused``)."""
        if is_free_text(reason, self._secrets):
            return
        self._record_refusal(
            principal, operation, subject, outcome="refused-secret-parameter", cause="secret-parameter-refused"
        )
        raise ServiceAPIError(422, "secret-parameter-refused", REASON_REFUSED_MESSAGE)

    def _replayed(self, mutation: _Mutation) -> tuple[int, dict[str, Any]] | None:
        """Return the stored answer of an accepted request with the same key, or ``None``.

        Raises:
            ServiceAPIError: ``409 idempotency-conflict`` for the same key with another request.
        """
        existing = self._access.projection.lookup_mutation(mutation.principal.actor, mutation.key_digest).value
        if existing is None:
            return None
        _require_matching(existing, mutation)
        if existing.state != "accepted":
            return None
        assert existing.response_status is not None
        assert existing.response_body is not None
        return existing.response_status, existing.response_body

    def _claim(self, mutation: _Mutation, resource_id: str) -> str:
        """Reserve and claim the receipt of a request, and return its identifier.

        Raises:
            ServiceAPIError: ``409 idempotency-conflict`` or ``409 idempotency-in-progress``.
        """
        projection = self._access.projection
        now = self._access.now()
        receipt = MutationReceipt(
            receipt_id=f"m-{uuid4().hex}",
            actor=mutation.principal.actor,
            key_digest=mutation.key_digest,
            operation=mutation.operation,
            request_fingerprint=mutation.fingerprint,
            reason=mutation.reason,
            resource_kind=mutation.resource_kind,  # ty: ignore[invalid-argument-type]
            resource_id=resource_id,
            created_at=now,
            updated_at=now,
        )
        stored, _created = projection.reserve_mutation(receipt, secrets=self._secrets)
        _require_matching(stored, mutation)
        if stored.state == "accepted" or not projection.claim_mutation(stored.receipt_id, secrets=self._secrets):
            raise ServiceAPIError(409, "idempotency-in-progress", _IN_PROGRESS_MESSAGE, mutation_id=stored.receipt_id)
        return stored.receipt_id

    def _complete(self, receipt_id: str, status: int, answer: AdapterActionAnswer) -> tuple[int, dict[str, Any]]:
        completed = self._access.projection.complete_mutation(
            receipt_id,
            response_status=status,
            response_body=answer.model_dump(mode="json"),
            flow_run_id=None,
            secrets=self._secrets,
        )
        assert completed.response_status is not None
        assert completed.response_body is not None
        return completed.response_status, completed.response_body

    def _checked(
        self, principal: Principal, data: bytes, checksum: str, *, allow_reserved_name: bool
    ) -> NewAdapterVersion:
        """Run every check of a file, and return what an install records of it.

        ``allow_reserved_name`` is the option of the request (decision of 2026-12-01).

        Raises:
            ServiceAPIError: the refusal of the first check that fails. The refusal is recorded.
        """
        settings = self._settings
        try:
            checked = check_adapter_file(
                data,
                checksum,
                limits=settings.limits,
                provided=settings.provided,
                machine=settings.machine,
                # A prebuilt file installs a name of the image only with the option (FR-020, 2026-12-01).
                reserved=partial(
                    check_reserved_file_name,
                    image_names=settings.image_adapter_names,
                    allow_reserved_name=allow_reserved_name,
                ),
            )
        except AdapterFileRefusedError as error:
            raise self._refusal(
                principal,
                INSTALL_OPERATION,
                _Subject(checksum, error.name, error.version),
                422,
                error.code,
                str(error),
                details=error.details,
            ) from None
        try:
            return checked.new_version(origin="api")
        except ValidationError:
            # The checks above hold every rule of the record; this answers a rule added there later.
            raise self._refusal(
                principal,
                INSTALL_OPERATION,
                _Subject(checksum, checked.name, checked.version),
                422,
                "adapter-declaration-invalid",
                "the declaration states a value that an adapter version cannot record",
            ) from None

    def _exists(self, principal: Principal, subject: _Subject) -> ServiceAPIError:
        return self._refusal(
            principal,
            INSTALL_OPERATION,
            subject,
            409,
            "adapter-version-exists",
            _EXISTS_MESSAGE.format(name=subject.name, version=subject.version),
        )

    def _refusal(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        principal: Principal,
        operation: str,
        subject: _Subject,
        status: int,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> ServiceAPIError:
        """Record the refusal of an install or an activation with its code, and return the answer of the refusal."""
        self._record_refusal(principal, operation, subject, outcome="rejected", cause=code)
        logger.info(
            "adapter action refused",
            operation=operation,
            code=code,
            adapter=subject.name,
            version=subject.version,
            sha256=subject.checksum,
        )
        return ServiceAPIError(status, code, message, details=details)

    def _record_refusal(
        self, principal: Principal, operation: str, subject: _Subject, *, outcome: str, cause: str
    ) -> None:
        event = adapter_event(
            _REFUSAL_EVENT_TYPES[operation],
            actor=principal.actor,
            operation=operation,
            name=subject.name,
            version=subject.version,
            sha256=subject.checksum,
            outcome=outcome,
            cause=cause,
            created_at=self._access.now(),
        )
        self._access.projection.record_audit(event, secrets=self._secrets)


def _adapter_name(key: SortKey) -> str:
    """Return the adapter name that a cursor of the adapter list holds.

    Raises:
        InvalidCursorError: the key is not one text.
    """
    if not isinstance(key, tuple) or len(key) != 1 or not isinstance(key[0], str):
        raise InvalidCursorError
    return key[0]


def _normalized(text: str) -> str | None:
    """Return the normal form of a version, or ``None`` for a text that is not a version."""
    try:
        return normalized_adapter_version(text)
    except ValueError:
        return None


def _source(kind: str, details: Mapping[str, str]) -> AdapterSourceResource:
    """Return the source of a history entry, with only the keys of its kind. Never a token."""
    fields = ("sha256",) if kind == "archive" else ()
    if kind == "adapter-source":
        fields = ("adapter_source", "address", "reference", "directory", "commit")
    return AdapterSourceResource.model_validate({"kind": kind, **{key: details.get(key) for key in fields}})


def _history_item(entry: HistoryEntry) -> AdapterHistoryItem:
    return AdapterHistoryItem(
        history_id=entry.history_id,
        action=entry.action,
        version=entry.adapter_version,
        previous_version=entry.previous_version,
        sha256=entry.sha256,
        actor=entry.actor,
        recorded_at=entry.recorded_at,
        reason=entry.reason,
        source=_source(entry.source_kind, entry.source),
        build_job_id=entry.build_job_id,
        invalid_configurations=entry.invalid_configurations,
        file_kept=entry.file_kept,
        reserved_name_override=entry.reserved_name_override,
    )


def _answer(action: AdapterAction, *, libraries_checked: bool) -> AdapterActionAnswer:
    """Return the answer of an install or an activation. A finding holds no message and no value of a setting."""
    configurations = [
        AdapterActionConfiguration(
            config_id=item.config_id,
            name=item.name,
            versions=[
                AdapterActionVersion(
                    registry_version=version.registry_version,
                    latest=version.latest,
                    schedules=[
                        AdapterScheduleUse(schedule_id=schedule_id, name=schedule_name)
                        for schedule_id, schedule_name in version.schedules
                    ],
                )
                for version in item.versions
            ],
            findings=[
                AdapterActionFinding(
                    registry_version=version.registry_version,
                    severity=finding.severity,
                    code=finding.code,
                    location=finding.location,
                )
                for version in item.versions
                for finding in version.findings
            ],
        )
        for item in action.configurations_not_valid
    ]
    return AdapterActionAnswer(
        adapter=AdapterActionTarget(name=action.adapter_name, version=action.adapter_version, sha256=action.sha256),
        previous_version=action.previous_version,
        check=action.check,
        history_id=action.history_id,
        configurations_not_valid=configurations,
        summary=AdapterActionSummary(validated=action.validated, not_valid=len(configurations)),
        libraries_checked=libraries_checked,
        reserved_name_override=action.source.reserved_name_override,
    )


def build_job_resource(job: BuildJob) -> BuildJobResource:
    """Return the answer of ``GET /api/adapter-builds/{build_job_id}`` for one build job.

    ``install`` is the body of the answer of the install that followed the build, or of its
    refusal. Never a token, a password or output of a process: the row holds none.
    """
    adapter = None
    if job.adapter_name is not None and job.adapter_version is not None:
        adapter = BuildJobAdapter(name=job.adapter_name, version=job.adapter_version, sha256=job.sha256)
    if job.source_kind == "archive":
        details = {"sha256": job.archive_sha256 or ""}
    else:
        details = {
            "adapter_source": job.adapter_source_name or "",
            "address": job.adapter_source_address or "",
            "reference": job.git_reference or "",
            "directory": job.directory or "",
            "commit": job.git_commit or "",
        }
    install = None if job.install_result is None else job.install_result.get("body")
    return BuildJobResource(
        build_job_id=job.build_job_id,
        state=job.state,
        cause=job.cause,
        message=job.message,
        adapter=adapter,
        source=_source(job.source_kind, {key: value for key, value in details.items() if value}),
        check=job.check,
        requested_by=job.requested_by,
        requested_at=job.requested_at,
        started_at=job.started_at,
        ended_at=job.ended_at,
        install=dict(install) if isinstance(install, dict) else None,
    )


def install_result(action: AdapterAction, *, libraries_checked: bool = True) -> dict[str, Any]:
    """Return the status and the body of the answer of an install, as ``POST /api/adapters/install/file`` gives them.

    The build job of a worker records it, so ``GET /api/adapter-builds/{build_job_id}`` can show
    the install that followed the build (contracts/http-api.md). A job that runs ``--check`` on an
    adapter source records the answer of the check, with ``libraries_checked`` false (FR-055).
    """
    changed = not action.check and action.outcome in {"registered", "restored"}
    status = _CHANGED_STATUS if changed else _UNCHANGED_STATUS
    return {"status": status, "body": _answer(action, libraries_checked=libraries_checked).model_dump(mode="json")}


def refusal_result(status: int, code: str, message: str, details: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Return the status and the error envelope of a refused install, as the route would answer it."""
    error: dict[str, Any] = {"code": code, "message": message, "status": status}
    if details:
        error["details"] = dict(details)
    return {"status": status, "body": {"error": error}}


def _fingerprint(request: Mapping[str, object]) -> str:
    """Return the digest of what a request asks for, which a repeat with the same key must match."""
    return sha256(canonical_json_bytes(dict(request))).hexdigest()


def _require_matching(stored: MutationReceipt, mutation: _Mutation) -> None:
    if (stored.resource_kind, stored.operation, stored.request_fingerprint) != (
        mutation.resource_kind,
        mutation.operation,
        mutation.fingerprint,
    ):
        raise ServiceAPIError(409, "idempotency-conflict", _IDEMPOTENCY_CONFLICT_MESSAGE, mutation_id=stored.receipt_id)


def _action_event(
    event_type: str, operation: str, principal: Principal, reason: str, now: datetime
) -> Callable[[AdapterAction], AuditEvent]:
    """Return the builder of the event of an install or an activation, which the store writes in its transaction."""

    def build(action: AdapterAction) -> AuditEvent:
        commit = action.source.details.get("commit")
        return adapter_event(
            event_type,
            actor=principal.actor,
            operation=operation,
            name=action.adapter_name,
            version=action.adapter_version,
            sha256=action.sha256,
            from_version=action.previous_version,
            reason=reason,
            source_kind=action.source.kind,
            git_commit=commit,
            build_job_id=action.source.build_job_id,
            invalid_configurations=len(action.configurations_not_valid),
            reserved_name_override=action.source.reserved_name_override,
            created_at=now,
        )

    return build


def _expired_event(operation: str, now: datetime) -> Callable[[AdapterVersionChange], AuditEvent]:
    """Return the builder of the event of an automatic removal (FR-058), by the reserved actor ``sync:expiry``."""

    def build(change: AdapterVersionChange) -> AuditEvent:
        version = change.version
        return adapter_event(
            ADAPTER_REMOVED,
            actor=EXPIRY_ACTOR,
            operation=operation,
            name=version.adapter_name,
            version=version.adapter_version,
            sha256=version.sha256,
            reason=EXPIRY_REASON,
            created_at=now,
        )

    return build


__all__ = [
    "ACTIVATE_OPERATION",
    "BUILDS_DISABLED_CODE",
    "BUILDS_DISABLED_MESSAGE",
    "FORBIDDEN_MESSAGE",
    "INFRAHUB_ADAPTER_NAME",
    "INSTALL_OPERATION",
    "MANAGE_ADAPTERS",
    "REMOVE_OPERATION",
    "AdapterActionAnswer",
    "AdapterActions",
    "AdapterDetail",
    "AdapterHistoryPage",
    "AdapterPage",
    "AdapterRegistrationSettings",
    "AdapterVersionDetail",
    "AdapterVersionResource",
    "BuildJobResource",
    "SourceAccepted",
    "build_job_resource",
    "install_result",
    "process_adapter_settings",
    "refusal_result",
]
