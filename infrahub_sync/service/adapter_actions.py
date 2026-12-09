# pylint: disable=too-many-lines  # the install and reads of the adapters, and the install of a source
"""The actions of the adapter routes (spec 031, contracts/http-api.md and contracts/adapter-file.md).

``adapter_routes`` mounts the routes; each route calls one method of ``AdapterActions``.
``adapter_models`` holds the answer models, which this module exports again.

Installing an adapter version selects code that later runs on a worker with the credentials of the
source and of the destination, so the install is the gate of that code. This module reads the
bytes and the metadata of a file. It never imports, runs or unpacks anything from it (FR-008).

An install requires ``manage-adapters`` (Adapter Managers and administrators). Removing a kept
version requires ``delete-adapter-versions`` (administrators). The route dependency checks the
permission before it reads the request body, and records a refusal.

No route installs a prebuilt adapter file or an uploaded source archive (FR-060 and FR-063 removed).
An install names an adapter source. An install of the version that is installed already, with the
same checksum, makes it active again (FR-014). In the transaction of an install that makes a version
active, the expiry task removes the stored source of each other version of the adapter that is not
active and that no unfinished run uses, and writes ``adapter.removed`` by ``sync:expiry`` for each
(FR-096, decisions of T261 and T262). An administrator removes a version that is not active with
``DELETE /adapters/{name}/versions/{version}`` (``adapter_removal``, decision of the product owner of
2026-12-08).

An install from an adapter source (``POST /adapters/install/adapter-source``, FR-061) names the
adapter source, a tag or a full commit and the directory of the project, never a token or an
address (``404 adapter-source-not-found`` when the adapter source does not exist). During the
request the Sync API reads the repository at the address stored with the adapter source, with its
token (FR-069), runs every check of FR-015 as data, reads the metadata of each locked wheel from
the package index (T235), and writes the stored source, the version row, the history entry and the
event in one transaction (FR-062, FR-091). No build job is created (T237). With ``check``, the
Sync API fetches the source and runs every check, and stores no version, no source and no history
entry (FR-055, T231).

No route activates a kept version (FR-056 removed): an account that holds ``manage-adapters`` goes back to an earlier
version by installing it again (FR-051).

Idempotency: an install takes ``Idempotency-Key``. The receipt stores the answer
and a fingerprint of the request, so a repeat with the same key returns the stored answer, and the
same key with another request is refused. A refusal releases the receipt. The transaction of an
install also stores the answer on the receipt (spec 037), so a repeat returns that answer, also after
the process stopped before it answered. A check writes nothing and stores its answer afterwards, only
while it holds its claim. A process that stops before the commit leaves the receipt claimed: once the
claim is older than the reclaim age, a repeat claims it again and runs the request. A first attempt
that reaches its transaction after such a reclaim writes nothing and answers
``409 idempotency-in-progress``.

Audit: each refusal writes ``adapter.install_refused`` with the code of the refusal in ``cause``,
and with the name and the version once they are known. No event, message or log line holds content
of the source other than names and versions, and no value of a setting.
"""

from __future__ import annotations

import os
import platform
from dataclasses import dataclass, field
from hashlib import sha256
from typing import TYPE_CHECKING, Any, Final
from uuid import uuid4

import structlog
from pydantic import ValidationError

from infrahub_sync.account_roles import Permission
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, ArchiveLimits
from infrahub_sync.adapter_files.declaration import INFRAHUB_ADAPTER_NAME
from infrahub_sync.adapter_files.git_source import read_repository
from infrahub_sync.adapter_files.libraries import packaged_provided_libraries
from infrahub_sync.adapter_files.source_archive import SOURCE_ARCHIVE_MAX_BYTES
from infrahub_sync.execution import LiveSecretValues, register_secret_values
from infrahub_sync.plan.canonical import canonical_json_bytes
from infrahub_sync.product_store import (
    AdapterSourceNotFoundError,
    AdapterVersionExistsError,
    InstallSource,
    MutationReceipt,
    NewAdapterVersion,
    ReceiptAnswer,
    ReceiptClaimLostError,
)
from infrahub_sync.product_store.adapter_installs import EXPIRY_ACTOR
from infrahub_sync.product_store.adapter_sources_stored import StoredSourceTooLargeError
from infrahub_sync.product_store.models import normalized_adapter_version
from infrahub_sync.product_store.worker_readiness import ready_counts

from .adapter_access_actions import KEY_NOT_CONFIGURED_MESSAGE, AccessValueUndecryptableError, token_of
from .adapter_bootstrap import BOOTSTRAP_ACTOR, ListedInstallError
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
    PendingInstallResource,
)
from .adapter_removal import REMOVE_OPERATION, AdapterRemovals
from .adapter_source_install import SourceInstallRefusedError, fetch_and_check
from .events import (
    ADAPTER_INSTALL_REFUSED,
    ADAPTER_INSTALLED,
    ADAPTER_REMOVAL_REFUSED,
    ADAPTER_REMOVED,
    adapter_event,
)
from .paging import InvalidCursorError, decode_cursor, encode_cursor, timestamp_cursor, timestamp_key
from .service import REASON_REFUSED_MESSAGE, ServiceAPIError, is_free_text
from .settings import (
    RuntimeNetwork,
    adapter_max_members,
    adapter_source_max_bytes,
    adapter_unpacked_max_bytes,
    runtime_network,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    from infrahub_sync.adapter_files.libraries import ProvidedLibraries
    from infrahub_sync.client.models import AdapterSourceInstallRequest
    from infrahub_sync.product_store import (
        AdapterSource as StoredAdapterSource,
    )
    from infrahub_sync.product_store import (
        AdapterVersion,
        AuditEvent,
    )
    from infrahub_sync.product_store.adapter_installs import (
        AdapterAction,
        AdapterOverview,
        HistoryEntry,
    )
    from infrahub_sync.product_store.adapter_versions import AdapterVersionChange

    from .adapter_source_install import FetchedSource
    from .auth import Principal
    from .credential_crypto import CredentialCipher
    from .maintained_adapters import MaintainedAdapter
    from .paging import FilterValue, SortKey
    from .service import AccountAccess, RunService

logger = structlog.get_logger(__name__)

MANAGE_ADAPTERS: Final = Permission.MANAGE_ADAPTERS.value
INSTALL_OPERATION: Final = "adapter-install"

FORBIDDEN_MESSAGE = "this action requires the Adapter Manager role or an administrator"
_INSTALL_RESOURCE_KIND: Final = "adapter_install"
# The event of a caller without the permission, by the operation that it asked for.
_REFUSAL_EVENT_TYPES: Final = {
    INSTALL_OPERATION: ADAPTER_INSTALL_REFUSED,
    REMOVE_OPERATION: ADAPTER_REMOVAL_REFUSED,
}
_CHANGED_STATUS: Final = 201
_UNCHANGED_STATUS: Final = 200
_ORIGIN_TEXTS: Final = {"api": "installed through the Sync API"}
_IDEMPOTENCY_CONFLICT_MESSAGE = "Idempotency-Key was already used by this actor for different content"
_IN_PROGRESS_MESSAGE = "the matching request is still being processed"
_NOT_FOUND_MESSAGE = "no adapter version has this name and this version"
_ADAPTER_NOT_FOUND_MESSAGE = "no adapter has this name"
_SOURCE_NOT_FOUND_MESSAGE = "no adapter source has the name {name!r}; `infrahub-sync adapters sources list` lists them"
_EXISTS_MESSAGE: Final = (
    "the adapter {name!r} already has a version {version!r} with another checksum; an adapter version does "
    "not change, so give the project another version"
)
_RECORD_MESSAGE: Final = "the declaration states a value that an adapter version cannot record"


@dataclass(frozen=True)
class AdapterRegistrationSettings:
    """What an install checks a file against. The Sync API reads it once, when it starts.

    ``limits`` are the three limits of the deployment. ``provided`` holds the libraries and the
    version of this Sync, and ``machine`` is the processor type of the Sync API process.
    ``source_max_bytes`` is the size limit of a stored source (``INFRAHUB_SYNC_ADAPTER_SOURCE_MAX_BYTES``,
    T225), and ``network`` the package indexes, the proxy variables and the certificates that an
    install reads with (T239).
    """

    limits: ArchiveLimits
    provided: ProvidedLibraries
    machine: str
    source_max_bytes: int = SOURCE_ARCHIVE_MAX_BYTES
    network: RuntimeNetwork = field(default_factory=lambda: runtime_network({}))


def process_adapter_settings(environ: Mapping[str, str] | None = None) -> AdapterRegistrationSettings:
    """Return the install settings of this Sync API process, from its environment and the Sync package.

    Raises:
        AdapterSettingsError: a variable of the adapter files or a package index setting holds a value
            that is not accepted, or the netrc file cannot be read.
        ValueError: the list of the libraries of the Sync package does not have the shape that Sync reads.
    """
    env = os.environ if environ is None else environ
    return AdapterRegistrationSettings(
        limits=ArchiveLimits(
            max_file_bytes=DEFAULT_ARCHIVE_LIMITS.max_file_bytes,
            max_unpacked_bytes=adapter_unpacked_max_bytes(env),
            max_members=adapter_max_members(env),
        ),
        provided=packaged_provided_libraries(),
        machine=platform.machine(),
        source_max_bytes=adapter_source_max_bytes(env),
        network=runtime_network(env),
    )


@dataclass(frozen=True)
class _Subject:
    """What a refusal knows of the file so far: nothing, its checksum, or also its name and version."""

    checksum: str | None = None
    name: str | None = None
    version: str | None = None


@dataclass(frozen=True)
class _Mutation:
    """One install request: who sent it, what it asks, and its idempotency key."""

    principal: Principal
    operation: str
    resource_kind: str
    fingerprint: str
    key_digest: str
    reason: str | None


@dataclass(frozen=True)
class _Claim:
    """The receipt of a request and the claim time that ``claim_mutation`` returned (spec 037)."""

    receipt_id: str
    claimed_at: str


class AdapterActions:
    """The actions of the adapter routes, over the product store of a ``RunService``."""

    def __init__(
        self, service: RunService, settings: AdapterRegistrationSettings, cipher: CredentialCipher | None = None
    ) -> None:
        self._service = service
        self._settings = settings
        self._cipher = cipher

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
        """Check the right to install an adapter, or the separate right to remove a version.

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
        ready = self._ready_counts()
        pending = self._pending_installs()
        return AdapterPage(
            items=[self._adapter(item, ready, pending) for item in page.items],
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
        ready = self._ready_counts()
        return AdapterDetail(
            **self._adapter(overview, ready, self._pending_installs()).model_dump(),
            versions=[self._resource(version, active, ready) for version in overview.versions],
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
        return self._resource(version, None if active is None else active.adapter_version, self._ready_counts())

    def _ready_counts(self) -> dict[tuple[str, str, str], int]:
        """Return how many sync workers that run have each version ready (FR-095, T251)."""
        return ready_counts(self._access.projection.read_worker_readiness())

    def _pending_installs(self) -> dict[str, PendingInstallResource]:
        """Return the pending install of each adapter that has one, by name (FR-097, T267)."""
        return {
            row.adapter_name: PendingInstallResource(
                kind=row.kind,
                version=row.adapter_version,
                tag=row.tag,
                commit=row.git_commit,
                cause=row.cause,
                recorded_at=row.recorded_at,
            )
            for row in self._access.projection.read_pending_installs()
        }

    def _resource(
        self, version: AdapterVersion, active_version: str | None, ready: Mapping[tuple[str, str, str], int]
    ) -> AdapterVersionResource:
        return AdapterVersionResource(
            name=version.adapter_name,
            version=version.adapter_version,
            state=version.state,
            kept=version.state == "registered",
            active=version.adapter_version == active_version,
            origin=version.origin,
            sha256=version.sha256,
            sync_versions=version.sync_versions,
            supports_this_sync_version=version.supports_sync_version(self._settings.provided.sync_version),
            registered_by=version.registered_by,
            registered_at=version.registered_at,
            ready_workers=ready.get((version.adapter_name, version.adapter_version, version.sha256), 0),
        )

    def _adapter(
        self,
        overview: AdapterOverview,
        ready: Mapping[tuple[str, str, str], int],
        pending: Mapping[str, PendingInstallResource],
    ) -> AdapterResource:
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
                ready_workers=ready.get((active_row.adapter_name, active_row.adapter_version, active_row.sha256), 0),
            )
        kept = [version for version in overview.versions if version.state == "registered"]
        return AdapterResource(
            name=overview.name,
            active=active,
            kept_versions=[version.adapter_version for version in kept],
            configurations=overview.configurations,
            pending_install=pending.get(overview.name),
        )

    # ------------------------------------------------------------------
    # Install from an adapter source, and the build jobs
    # ------------------------------------------------------------------

    def install_adapter_source(
        self, principal: Principal, body: AdapterSourceInstallRequest, *, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Fetch, check and install a version from an adapter source in the request (FR-055, FR-061, FR-062).

        The Sync API reads the repository at the address stored with the adapter source, with its
        token (FR-069), checks the source as data (FR-015, FR-075) and reads the metadata of each
        locked wheel (T235). An install writes the stored source, the version row, the history
        entry and the event in one transaction, and answers ``201`` when the active version changed
        and ``200`` otherwise. With ``check``, nothing is stored and the answer is ``200``. No build
        job is created and no flow run starts. The route runs this method in the thread pool, so the
        fetch does not hold the event loop; no store transaction is open during the fetch.

        Raises:
            ServiceAPIError: ``422 secret-parameter-refused``, ``404 adapter-source-not-found``, a
                refusal of the key, ``503 credential-key-not-configured``, ``500
                adapter-access-undecryptable``, or the refusal of a check (``422``, or ``502`` for a
                repository or a package index that did not answer). The refusal is recorded with its
                code, and nothing is stored.
        """
        for text in (body.reason, body.reference, body.directory):
            if text is not None:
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
        projection = self._access.projection
        stored, claimed_at = self._claim(mutation, f"adapter-source:{body.adapter_source}")
        if claimed_at is None:
            # The first attempt stored its answer after the lookup of `_replayed` (FR-005).
            return _stored_answer(stored)
        receipt_id = stored.receipt_id
        # The receipt is released on every exit but an answer, a stop that is not an `Exception`
        # included, so a retry with the same key runs again instead of answering
        # `409 idempotency-in-progress` (issue 469). The release names the claim time: after the
        # transaction that stored the answer the receipt is `accepted`, and after a lost claim a newer
        # attempt holds it, so in both cases the release changes nothing.
        answered = False
        try:
            self._install_adapter_source(principal, body, _Claim(receipt_id, claimed_at))
            answered = True
        except ReceiptClaimLostError:
            # A newer attempt holds the receipt: the release in `finally` leaves its claim in place.
            logger.warning("adapter install claim lost", adapter_source=body.adapter_source, mutation_id=receipt_id)
            raise ServiceAPIError(
                409, "idempotency-in-progress", _IN_PROGRESS_MESSAGE, mutation_id=receipt_id
            ) from None
        finally:
            if not answered:
                projection.release_mutation(receipt_id, claimed_at=claimed_at, secrets=self._secrets)
        # The answer stored with the install or the check, so the first answer and a repeat are the same.
        completed = projection.lookup_mutation(principal.actor, mutation.key_digest).value
        assert completed is not None
        assert completed.response_status is not None
        assert completed.response_body is not None
        return completed.response_status, completed.response_body

    def _install_adapter_source(self, principal: Principal, body: AdapterSourceInstallRequest, claim: _Claim) -> None:
        """Fetch and check the source, then install it or check it, and store the answer on the receipt of ``claim``.

        Raises:
            ReceiptClaimLostError: a newer attempt claimed the receipt. Nothing was written.
        """
        projection = self._access.projection
        adapter_source = projection.read_adapter_source(body.adapter_source)
        if adapter_source is None:
            raise self._refusal(
                principal,
                INSTALL_OPERATION,
                _Subject(),
                404,
                "adapter-source-not-found",
                _SOURCE_NOT_FOUND_MESSAGE.format(name=body.adapter_source),
                details={"name": body.adapter_source},
            )
        token = self._token(adapter_source)
        network = self._settings.network
        # Before any program runs: the output of `git` and the log lines lose these values.
        register_secret_values(network.secret_values)
        try:
            fetched = fetch_and_check(
                address=adapter_source.address,
                reference=body.reference,
                directory=body.directory,
                token=token,
                provided=self._settings.provided,
                network=network,
                max_source_bytes=self._settings.source_max_bytes,
                read=read_repository,
            )
        except SourceInstallRefusedError as error:
            subject = _Subject(name=error.name, version=error.version)
            raise self._refusal(
                principal, INSTALL_OPERATION, subject, error.status, error.code, str(error), details=error.details
            ) from None
        origin = InstallSource(
            kind="adapter-source",
            details={
                "runtime": "git-directory",
                "adapter_source": adapter_source.name,
                "address": adapter_source.address,
                "reference": body.reference,
                "directory": body.directory,
                "commit": fetched.commit,
            },
        )
        if body.check:
            action = projection.check_adapter_declaration(
                fetched.name, fetched.version, fetched.source.declaration, source=origin, secrets=self._secrets
            )
            logger.info(
                "adapter source checked",
                adapter=action.adapter_name,
                version=action.adapter_version,
                invalid_configurations=len(action.configurations_not_valid),
            )
            result = install_result(action, libraries_checked=True)
            # A check writes nothing: its answer is stored only while the receipt holds its claim.
            projection.complete_mutation(
                claim.receipt_id,
                response_status=result["status"],
                response_body=result["body"],
                flow_run_id=None,
                claimed_at=claim.claimed_at,
                secrets=self._secrets,
            )
            return
        self._install_fetched(principal, body, adapter_source, fetched, origin, claim)

    def _install_fetched(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        principal: Principal,
        body: AdapterSourceInstallRequest,
        adapter_source: StoredAdapterSource,
        fetched: FetchedSource,
        origin: InstallSource,
        claim: _Claim,
    ) -> None:
        """Write the stored source, the version row, the history entry, the event and the answer in one transaction."""
        subject = _Subject(checksum=fetched.stored.sha256, name=fetched.name, version=fetched.version)
        try:
            new = _new_version(fetched, adapter_source, reference=body.reference, directory=body.directory)
        except ValidationError:
            raise self._refusal(
                principal, INSTALL_OPERATION, subject, 422, "adapter-declaration-invalid", _RECORD_MESSAGE
            ) from None
        now = self._access.now()
        try:
            action = self._access.projection.install_adapter_version(
                new,
                stored_source=fetched.stored,
                max_source_bytes=self._settings.source_max_bytes,
                actor=principal.actor,
                reason=body.reason,
                source=origin,
                secrets=self._secrets,
                now=now,
                event_for=_installed_event(principal.actor, body.reason, now),
                expired_event_for=_expired_event(now),
                require_adapter_source=True,
                answer=ReceiptAnswer(
                    receipt_id=claim.receipt_id,
                    claimed_at=claim.claimed_at,
                    status=_CHANGED_STATUS,
                    body_for=_install_body,
                    status_for=_install_status,
                ),
            )
        except AdapterSourceNotFoundError:
            # Deleted, and maybe created again with another address, during the fetch (T270).
            raise self._refusal(
                principal,
                INSTALL_OPERATION,
                subject,
                404,
                "adapter-source-not-found",
                _SOURCE_NOT_FOUND_MESSAGE.format(name=adapter_source.name),
                details={"name": adapter_source.name},
            ) from None
        except AdapterVersionExistsError:
            raise self._refusal(
                principal,
                INSTALL_OPERATION,
                subject,
                409,
                "adapter-version-exists",
                _EXISTS_MESSAGE.format(name=new.adapter_name, version=new.adapter_version),
            ) from None
        except StoredSourceTooLargeError as error:
            raise self._refusal(
                principal, INSTALL_OPERATION, subject, 422, error.code, str(error), details=error.details
            ) from None
        logger.info(
            "adapter source installed",
            adapter=action.adapter_name,
            version=action.adapter_version,
            sha256=action.sha256,
            previous_version=action.previous_version,
        )

    # ------------------------------------------------------------------
    # Install of a listed version by a start (T273)
    # ------------------------------------------------------------------

    def install_listed(
        self, listed: MaintainedAdapter, adapter_source: StoredAdapterSource, *, reason: str
    ) -> AdapterAction:
        """Install the version that the list of maintained adapters names, as a start (FR-031, FR-032, FR-097).

        The same steps as an install through the Sync API: the Sync API reads the repository of the
        adapter source at the listed commit, with its token, runs every check of FR-015 as data,
        reads the metadata of each locked wheel, and writes the stored source, the version row, the
        history entry and ``adapter.installed`` in one transaction. The actor is the reserved actor of
        a start, :data:`BOOTSTRAP_ACTOR`, and the history records the listed tag as the reference.
        No receipt is written: a start sends no ``Idempotency-Key``.

        Raises:
            ListedInstallError: with the cause code of the refusal, after ``adapter.install_refused``
                by the actor of a start was recorded. Nothing was stored.
        """
        subject = _Subject(name=listed.name, version=listed.version)
        try:
            token = self._token(adapter_source)
        except ServiceAPIError as error:
            raise self._start_refusal(subject, error.code) from None
        network = self._settings.network
        register_secret_values(network.secret_values)
        try:
            fetched = fetch_and_check(
                address=adapter_source.address,
                reference=listed.commit,
                directory=listed.directory,
                token=token,
                provided=self._settings.provided,
                network=network,
                max_source_bytes=self._settings.source_max_bytes,
                read=read_repository,
            )
        except SourceInstallRefusedError as error:
            raise self._start_refusal(_Subject(name=error.name, version=error.version), error.code) from None
        subject = _Subject(checksum=fetched.stored.sha256, name=fetched.name, version=fetched.version)
        if (fetched.name, fetched.version) != (listed.name, listed.version):
            # The list names another adapter or version than the declaration at the listed commit.
            raise self._start_refusal(subject, "adapter-declaration-invalid")
        try:
            new = _new_version(fetched, adapter_source, reference=listed.tag, directory=listed.directory)
        except ValidationError:
            raise self._start_refusal(subject, "adapter-declaration-invalid") from None
        origin = InstallSource(
            kind="adapter-source",
            details={
                "runtime": "git-directory",
                "adapter_source": adapter_source.name,
                "address": adapter_source.address,
                "reference": listed.tag,
                "directory": listed.directory,
                "commit": fetched.commit,
            },
        )
        now = self._access.now()
        try:
            action = self._access.projection.install_adapter_version(
                new,
                stored_source=fetched.stored,
                max_source_bytes=self._settings.source_max_bytes,
                actor=BOOTSTRAP_ACTOR,
                reason=reason,
                source=origin,
                secrets=self._secrets,
                now=now,
                event_for=_installed_event(BOOTSTRAP_ACTOR, reason, now),
                expired_event_for=_expired_event(now),
                require_adapter_source=True,
            )
        except AdapterSourceNotFoundError:
            raise self._start_refusal(subject, "adapter-source-not-found") from None
        except AdapterVersionExistsError:
            raise self._start_refusal(subject, "adapter-version-exists") from None
        except StoredSourceTooLargeError as error:
            raise self._start_refusal(subject, error.code) from None
        logger.info(
            "listed adapter version installed at start",
            adapter=action.adapter_name,
            version=action.adapter_version,
            sha256=action.sha256,
            previous_version=action.previous_version,
        )
        return action

    def _start_refusal(self, subject: _Subject, code: str) -> ListedInstallError:
        """Record the refusal of an install by a start with its code, and return the error to raise."""
        event = adapter_event(
            ADAPTER_INSTALL_REFUSED,
            actor=BOOTSTRAP_ACTOR,
            operation=INSTALL_OPERATION,
            name=subject.name,
            version=subject.version,
            sha256=subject.checksum,
            outcome="rejected",
            cause=code,
            created_at=self._access.now(),
        )
        self._access.projection.record_audit(event, secrets=self._secrets)
        return ListedInstallError(code)

    def _token(self, adapter_source: StoredAdapterSource) -> str | None:
        """Return the token of the adapter source, decrypted into the redaction registry of the request.

        Raises:
            ServiceAPIError: ``503 credential-key-not-configured`` or ``500 adapter-access-undecryptable``.
        """
        if adapter_source.token is None:
            return None
        if self._cipher is None:
            raise ServiceAPIError(503, "credential-key-not-configured", KEY_NOT_CONFIGURED_MESSAGE)
        try:
            return token_of(self._cipher, adapter_source)
        except AccessValueUndecryptableError as error:
            logger.warning("adapter source token undecryptable", adapter_source=error.subject, cause=error.reason)
            raise ServiceAPIError(
                500, "adapter-access-undecryptable", str(error), details={"kind": error.kind, "name": error.subject}
            ) from None

    # ------------------------------------------------------------------
    # Removal
    # ------------------------------------------------------------------

    def remove(
        self, principal: Principal, name: str, version: str, reason: str | None, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Remove one adapter version that is not active, and answer its resource (``adapter_removal``).

        Raises:
            ServiceAPIError: a refusal of the request; see :meth:`AdapterRemovals.remove`.
        """
        removals = AdapterRemovals(self._access, resource=self._resource, secrets=self._secrets)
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
        return _stored_answer(existing)

    def _claim(self, mutation: _Mutation, resource_id: str) -> tuple[MutationReceipt, str | None]:
        """Reserve and claim the receipt of a request, and return the stored receipt and its claim time.

        The claim time is ``None`` when the receipt is ``accepted`` already: an earlier attempt
        stored its answer after the lookup of :meth:`_replayed`, and the caller returns that answer.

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
        if stored.state == "accepted":
            return stored, None
        claimed_at = projection.claim_mutation(stored.receipt_id, secrets=self._secrets)
        if claimed_at is None:
            raise ServiceAPIError(409, "idempotency-in-progress", _IN_PROGRESS_MESSAGE, mutation_id=stored.receipt_id)
        return stored, claimed_at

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
        """Record the refusal of an install with its code, and return the answer of the refusal."""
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


def _new_version(
    fetched: FetchedSource, adapter_source: StoredAdapterSource, *, reference: str, directory: str
) -> NewAdapterVersion:
    """Return the row of a fetched version, installed from ``adapter_source`` at ``reference``.

    Raises:
        ValidationError: the declaration states a value that a version row does not accept.
    """
    return NewAdapterVersion.model_validate(
        {
            "adapter_name": fetched.name,
            "adapter_version": fetched.version,
            "sha256": fetched.stored.sha256,
            "declaration": fetched.source.declaration.model_dump(mode="json"),
            "sync_versions": fetched.source.declaration.sync_versions,
            "libraries": fetched.libraries,
            "origin": "api",
            "adapter_source_name": adapter_source.name,
            "adapter_source_address": adapter_source.address,
            "git_reference": reference,
            "directory": directory,
            "git_commit": fetched.commit,
            "lock_sha256": fetched.lock_sha256,
        }
    )


def _installed_event(actor: str, reason: str | None, now: datetime) -> Callable[[AdapterAction], AuditEvent]:
    """Return the builder of the event of an install, which the transaction of the install writes."""

    def build(action: AdapterAction) -> AuditEvent:
        return adapter_event(
            ADAPTER_INSTALLED,
            actor=actor,
            operation=INSTALL_OPERATION,
            name=action.adapter_name,
            version=action.adapter_version,
            sha256=action.sha256,
            from_version=action.previous_version,
            reason=reason,
            source_kind=action.source.kind,
            git_commit=action.source.details.get("commit"),
            invalid_configurations=len(action.configurations_not_valid),
            created_at=now,
        )

    return build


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
    fields: tuple[str, ...] = ()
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
        invalid_configurations=entry.invalid_configurations,
        file_kept=entry.file_kept,
    )


def _answer(action: AdapterAction, *, libraries_checked: bool) -> AdapterActionAnswer:
    """Return the answer of an install. A finding holds no message and no value of a setting."""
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
    )


def install_result(action: AdapterAction, *, libraries_checked: bool = True) -> dict[str, Any]:
    """Return the status and the body of the answer of an install: ``201`` when the active version changed.

    The install from an adapter source answers with it in the request (contracts/http-api.md). The
    active version changed when the install recorded a history entry, also for a kept version whose
    row the install left unchanged.
    """
    changed = not action.check and action.changed_active_version
    status = _CHANGED_STATUS if changed else _UNCHANGED_STATUS
    return {"status": status, "body": _answer(action, libraries_checked=libraries_checked).model_dump(mode="json")}


def _install_status(action: AdapterAction) -> int:
    """Return the status of the answer of an install, from the action of its transaction; no store call."""
    return install_result(action)["status"]


def _install_body(action: AdapterAction) -> dict[str, Any]:
    """Return the body of the answer of an install, from the action of its transaction; no store call."""
    return install_result(action)["body"]


def _fingerprint(request: Mapping[str, object]) -> str:
    """Return the digest of what a request asks for, which a repeat with the same key must match."""
    return sha256(canonical_json_bytes(dict(request))).hexdigest()


def _stored_answer(receipt: MutationReceipt) -> tuple[int, dict[str, Any]]:
    """Return the status and the body that an ``accepted`` receipt stores."""
    assert receipt.response_status is not None
    assert receipt.response_body is not None
    return receipt.response_status, receipt.response_body


def _require_matching(stored: MutationReceipt, mutation: _Mutation) -> None:
    if (stored.resource_kind, stored.operation, stored.request_fingerprint) != (
        mutation.resource_kind,
        mutation.operation,
        mutation.fingerprint,
    ):
        raise ServiceAPIError(409, "idempotency-conflict", _IDEMPOTENCY_CONFLICT_MESSAGE, mutation_id=stored.receipt_id)


def _expired_event(now: datetime) -> Callable[[AdapterVersionChange], AuditEvent]:
    """Return the builder of the event of the removal of a stored source by the expiry task (FR-021, FR-096).

    The event is ``adapter.removed`` by the reserved actor ``sync:expiry``, with the operation of the
    install whose transaction ran the expiry task (decision of T262).
    """

    def build(change: AdapterVersionChange) -> AuditEvent:
        version = change.version
        return adapter_event(
            ADAPTER_REMOVED,
            actor=EXPIRY_ACTOR,
            operation=INSTALL_OPERATION,
            name=version.adapter_name,
            version=version.adapter_version,
            sha256=version.sha256,
            created_at=now,
        )

    return build


def _action_event(
    event_type: str, operation: str, principal: Principal, reason: str | None, now: datetime
) -> Callable[[AdapterAction], AuditEvent]:
    """Return the builder of the event of an install, which the store writes in its transaction."""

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
            invalid_configurations=len(action.configurations_not_valid),
            created_at=now,
        )

    return build


__all__ = [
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
    "install_result",
    "process_adapter_settings",
]
