# pylint: disable=too-many-lines  # the stored credential routes, and the releases to the worker of a run and of a build job
"""The requests, answers and actions of the stored credential routes (spec 027, contracts/http-api.md).

``credential_routes`` mounts the routes; each route calls one method of ``CredentialActions``.
``credential_models`` holds the request and answer models, which this module exports again.

Rights: every check names one permission, ``manage-credentials``, which administrators hold
(FR-015). A later version can give it to a role without changing the routes. The check runs in a
route dependency, so a caller without it is refused before the request body is checked.

Values: a request that creates a credential or changes its value holds secrets. The action adds
them to the redaction registry of the request before any other check, so every message the
request writes afterwards is redacted. No answer holds a value, and a refused request is never
repeated in its answer. The values are encrypted with the key of the Sync API inside the store's
transaction; the store keeps the ciphertext only.

Idempotency: a mutating request takes ``Idempotency-Key``. Its receipt stores the answer, the
credential resource, which holds no value, and a keyed fingerprint of the request
(``CredentialCipher.request_fingerprint``): an unkeyed digest of a short password could be
reversed by trying candidates.

Audit: each accepted change writes one event in the transaction of the change
(``credential.created``, ``credential.value_changed``, ``credential.updated``,
``credential.deleted``), with the name and the revision; a refused right or a refused description
writes ``credential.refused``. No event holds a value.

Deletion: ``CredentialActions.delete`` removes a credential that nothing current names. The store
refuses it while the latest version of a configuration, or a schedule that is not deleted, names
the credential, and the answer is ``409 credential-in-use`` with those configurations and
schedules in ``details`` (FR-010). The receipt of a deletion stores the status ``204`` and an
empty body, so a repeat with the same key answers ``204`` again and not ``404``.

Release: ``CredentialActions.release`` answers the worker route (research R5), the only answer
that holds a value. It checks that a worker claimed the execution and that the execution has
not ended, reads which credential each block of the run's stored version names, checks every
block the stage needs, and only then decrypts. It writes the ``run_credential_uses`` rows and
the ``credential.released`` event in one transaction, and takes no ``Idempotency-Key``: a
receipt would store the answer, which holds the values.

Build access: ``CredentialActions.release_build_access`` answers the worker route of a build job
(spec 031, FR-069, constitution principle VI, third exception). It releases the token of the
adapter source of the job, paired with its stored address, only to the ``worker`` account, only
while the job is ``building`` before its deadline, and only to the worker presenting the proof
it bound to the job when it took it. It writes the
``adapter.build_access_released`` event, which names the build job and the adapter source, and takes no
``Idempotency-Key``: a receipt would store the answer, which holds the values.

Earlier proposed changes of a schedule: ``CredentialActions.proposed_change_states`` answers the
second worker route. A scheduled start with branch review reads these states before its run
exists, so the worker can receive no value for it. The Sync API decrypts the destination token,
reads Infrahub and answers with the states only. The address and the proposed-change identifiers
come from the stored version and the stored branch rows, never from the request. It writes a log
line and no event, as the destination schema read does (``destination_credential_values``): no
value leaves the Sync API, and ``run_credential_uses`` needs a run.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from hashlib import sha256
from itertools import starmap
from typing import TYPE_CHECKING, Any, Final, cast
from uuid import uuid4

import structlog

from infrahub_sync.client.models import DEFAULT_LIMIT
from infrahub_sync.configuration import ConfigurationPackageParseError, parse_stored_configuration_package
from infrahub_sync.configuration.capabilities import (
    PACKAGED_DECLARATIONS,
    DestinationSchemaReadError,
    UnknownCredentialMethodError,
    credential_field_map,
)
from infrahub_sync.configuration.credential_admission import STAGE_CREDENTIAL_BLOCKS
from infrahub_sync.configuration.credentials import CredentialConfigurationError
from infrahub_sync.configuration.runtime import resolve_runtime_instance
from infrahub_sync.execution import LiveSecretValues, register_secret_values
from infrahub_sync.plan.canonical import canonical_json_bytes
from infrahub_sync.product_store import (
    CredentialInUseError,
    CredentialNameTakenError,
    CredentialUse,
    MutationReceipt,
    StoredCredential,
    StoredCredentialInvalidError,
    StoredCredentialNotFoundError,
)
from infrahub_sync.product_store.adapter_versions import declarations_of_configuration
from infrahub_sync.product_store.claim_proof import CLAIM_PROOF_REFUSED, ReleaseClaim, verifier
from infrahub_sync.product_store.models import is_credential_field_set

from . import branch_review
from .adapter_access_actions import AccessValueUndecryptableError, token_of
from .adapter_access_models import ReleaseBuildAccessRequest, ReleasedBuildAccess, ReleasedSource
from .adapter_actions import BUILDS_DISABLED_CODE, BUILDS_DISABLED_MESSAGE
from .credential_crypto import CredentialDecryptionError
from .credential_models import (
    CreateCredentialRequest,
    CredentialPage,
    CredentialResource,
    CredentialValueRequest,
    DescribeCredentialRequest,
    ProposedChangeStates,
    ReleaseCredentialsRequest,
    ReleasedBlock,
    ReleasedCredentials,
)
from .events import (
    ADAPTER_BUILD_ACCESS_RELEASED,
    CREDENTIAL_CREATED,
    CREDENTIAL_DELETED,
    CREDENTIAL_REFUSED,
    CREDENTIAL_UPDATED,
    CREDENTIAL_VALUE_CHANGED,
    adapter_access_event,
    credential_event,
    credentials_released_event,
)
from .failure_cause import failure_class
from .service import ServiceAPIError, stored_version_refusal
from .settings import ENCRYPTION_KEY_ENV

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from datetime import datetime

    from pydantic import SecretStr

    from infrahub_sync.configuration import ConfigurationPackage
    from infrahub_sync.product_store import (
        AdapterSource,
        AuditEvent,
        BuildJob,
        PrefectExecutionLink,
        ProductRun,
    )
    from infrahub_sync.product_store.models import CredentialBlock, CredentialStage

    from .auth import Principal
    from .credential_crypto import CredentialCipher
    from .service import AccountAccess, RunService

logger = structlog.get_logger(__name__)

# The one permission of the credential checks (FR-015). Administrators hold it.
MANAGE_CREDENTIALS: Final = "manage-credentials"
CREDENTIAL_VALUE_MAX_LENGTH: Final = 4096
CREATE_OPERATION: Final = "credential-create"
SET_VALUE_OPERATION: Final = "credential-set-value"
DESCRIBE_OPERATION: Final = "credential-describe"
DELETE_OPERATION: Final = "credential-delete"
RELEASE_OPERATION: Final = "credential-release"
BUILD_ACCESS_RELEASE_OPERATION: Final = "adapter-build-access-release"

# The blocks each stage builds (research R5). A saved-plan apply, a resume and a verify build the
# destination only, as `flow.py` resolves them; a plan and a sync, scheduled or not, build both.
STAGE_BLOCKS: Final[dict[str, tuple[CredentialBlock, ...]]] = {
    # One table for the run-start check and the release, so the two cannot disagree.
    stage: STAGE_CREDENTIAL_BLOCKS[stage]
    for stage in ("plan", "sync", "apply", "resume", "verify")
}

FORBIDDEN_MESSAGE = f"this action needs the {MANAGE_CREDENTIALS} permission, which administrators hold"
KEY_NOT_CONFIGURED_MESSAGE = (
    f"{ENCRYPTION_KEY_ENV} is not set, so the Sync API cannot store a credential value; "
    "the operator of the Sync API sets it"
)
FIELDS_INVALID_MESSAGE = (
    "a credential holds a token, a username and a password, or a username and a token; each value holds "
    f"1 to {CREDENTIAL_VALUE_MAX_LENGTH} characters and no control character"
)
DESCRIPTION_REFUSED_MESSAGE = "description must not contain a secret or a token"
_IDEMPOTENCY_CONFLICT_MESSAGE = "Idempotency-Key was already used by this actor for different content"
_IN_PROGRESS_MESSAGE = "the matching request is still being processed"
_NOT_FOUND_MESSAGE = "no stored credential has the name {name!r}"
_RUN_NOT_FOUND_MESSAGE = "no run has this identifier"
_NOT_IN_PROGRESS_MESSAGE = (
    "no execution of this run with this flow run identifier is claimed by a worker and still in progress"
)
_VERSION_UNAVAILABLE_MESSAGE = "the configuration version of this run cannot be read"
_SCHEDULE_NOT_FOUND_MESSAGE = "no schedule has this identifier"
_SCHEDULE_VERSION_UNAVAILABLE_MESSAGE = "the configuration version of this schedule cannot be read"
_DESTINATION_CREDENTIAL_NOT_NAMED_MESSAGE = (
    "the destination of this schedule names no stored credential, so the Sync API does not read its proposed changes"
)
_PROPOSED_CHANGE_READ_FAILED_MESSAGE = (
    "the earlier proposed changes of this schedule could not be read from Infrahub; details.failure names the class"
)
# The branch rows whose proposed change a scheduled start reads before it creates its run.
_EARLIER_BRANCH_STATES: Final = ("pending", "open")
# A registered package reads nothing from a directory (`flow._NO_CONFIGURATION_DIRECTORY`).
_NO_CONFIGURATION_DIRECTORY: Final = ""
# The declarations that this module gives to each reader of adapter facts: the ones stored in the
# Sync package. This module is an entry point, so it names the source; no reader names one.
_DECLARATIONS = PACKAGED_DECLARATIONS
_BLOCK_CREDENTIAL_NOT_FOUND_MESSAGE = (
    "the {block} names the stored credential {name!r}, which does not exist; an administrator creates it "
    "with `infrahub-sync credentials create {name}`"
)
_FIELD_MISSING_MESSAGE = "the stored credential {name!r} of the {block} does not hold: {fields}"
_METHOD_UNKNOWN_MESSAGE = "the {block} uses an adapter or an auth_method for which no stored field is known"
_UNDECRYPTABLE_MESSAGE = (
    "the value of the stored credential {name!r} of the {block} cannot be decrypted with the current key"
)
_IN_USE_MESSAGE = (
    "the stored credential {name!r} is in use: the latest version of a configuration, or a schedule that is "
    "not deleted, names it; register a version that names another credential, or change or delete the schedule"
)
_EXISTS_MESSAGE = "a stored credential already has the name {name!r}; change its value instead"
_BUILD_NOT_FOUND_MESSAGE = "no build job has this identifier"
_BUILD_NOT_IN_PROGRESS_MESSAGE = "the build job is not building, or another worker took it"
_BUILD_SOURCE_MISSING_MESSAGE = (
    "the adapter source of the build job no longer exists with the address that the job recorded"
)
_ACCESS_UNDECRYPTABLE_MESSAGE = "{what} cannot be decrypted with the current key; an administrator sets it again"


@dataclass(frozen=True)
class _BlockCredential:
    """One block that names a credential that exists and holds the fields the block needs."""

    block: CredentialBlock
    credential: StoredCredential
    fields: tuple[str, ...]


def credential_resource(credential: StoredCredential) -> CredentialResource:
    """Return the answer of one credential."""
    return CredentialResource(
        name=credential.name,
        description=credential.description,
        fields=list(credential.fields),
        revision=credential.current_revision,
        created_by=credential.created_by,
        created_at=credential.created_at,
        updated_by=credential.updated_by,
        updated_at=credential.updated_at,
    )


def _valid_value(value: str) -> bool:
    return 0 < len(value) <= CREDENTIAL_VALUE_MAX_LENGTH and not any(
        unicodedata.category(character) == "Cc" for character in value
    )


@dataclass(frozen=True)
class _Mutation:
    """One mutating request: who sent it, its key, its operation, the credential it names and its content."""

    principal: Principal
    idempotency_key: str
    operation: str
    name: str
    content: dict[str, Any]


class CredentialActions:
    """The actions of the stored credential routes, over the product store of a ``RunService``.

    ``cipher`` is ``None`` when the application was built without ``INFRAHUB_SYNC_ENCRYPTION_KEY``,
    which only a test does (a Sync API process refuses to start without it): the list and the view
    answer, and every change answers ``503 credential-key-not-configured``.

    ``source_builds`` is the value of ``INFRAHUB_SYNC_SOURCE_BUILDS`` that the Sync API read when it
    started: with ``False``, the release route of a build job refuses every job (FR-068a).
    """

    def __init__(self, service: RunService, cipher: CredentialCipher | None, *, source_builds: bool = True) -> None:
        self._service = service
        self._cipher = cipher
        self._source_builds = source_builds

    @property
    def _access(self) -> AccountAccess:
        return self._service.accounts

    @property
    def _process_secrets(self) -> tuple[str, ...]:
        """Return the secrets of the process, without the values this request registered.

        The receipt, the answer and the event hold only text the service wrote: the name, which
        matches the name pattern, identifiers, times, and a description that passed the free-text
        check against every secret, the request's values included. Redacting them with the
        request's values would corrupt a name that equals a value, such as a username named like
        its credential, and a repeat of the request would no longer match its receipt.
        """
        secrets = self._access.secrets
        return secrets.fixed if isinstance(secrets, LiveSecretValues) else tuple(secrets)

    # ------------------------------------------------------------------
    # Rights
    # ------------------------------------------------------------------

    def require_permission(self, principal: Principal, permission: str, operation: str) -> None:
        """Refuse a caller that does not hold ``permission``, and record the refusal.

        Administrators hold ``manage-credentials``, the only permission of these routes.

        Raises:
            ServiceAPIError: ``403 forbidden``.
        """
        if permission == MANAGE_CREDENTIALS and principal.administrator:
            return
        self._record_refusal(principal, operation, outcome="refused-authorization", cause=permission)
        raise ServiceAPIError(403, "forbidden", FORBIDDEN_MESSAGE)

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def list_credentials(self, offset: int = 0, limit: int = DEFAULT_LIMIT) -> CredentialPage:
        """Return one page of credentials sorted by name."""
        page = self._access.projection.list_stored_credentials(offset=offset, limit=limit)
        items = [credential_resource(credential) for credential in page.items]
        return CredentialPage(items=items, next_offset=offset + len(items) if page.has_more else None)

    def read_credential(self, name: str) -> CredentialResource:
        """Return one credential by its name.

        Raises:
            ServiceAPIError: ``404 credential-not-found``.
        """
        credential = self._access.projection.lookup_stored_credential(name)
        if credential is None:
            raise _not_found(name)
        return credential_resource(credential)

    # ------------------------------------------------------------------
    # Changes
    # ------------------------------------------------------------------

    def create(
        self, principal: Principal, request: CreateCredentialRequest, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Create a credential with revision 1 and answer ``201`` with it.

        Raises:
            ServiceAPIError: ``503 credential-key-not-configured``, ``422 secret-parameter-refused``,
                ``422 credential-fields-invalid``, ``409 credential-exists``, or a refusal of the key.
        """
        values = request.values()
        register_secret_values(values.values())
        cipher = self._require_cipher()
        self._require_safe_description(principal, CREATE_OPERATION, request.name, request.description)
        _require_field_set(values)
        mutation = _Mutation(
            principal,
            idempotency_key,
            CREATE_OPERATION,
            request.name,
            {"name": request.name, "description": request.description, **values},
        )

        def act(now: datetime) -> StoredCredential:
            return self._access.projection.create_stored_credential(
                name=request.name,
                description=request.description,
                fields=tuple(values),
                encrypt=_encrypt(cipher, values),
                actor=principal.actor,
                now=now,
                event_for=_accepted(CREDENTIAL_CREATED, principal, CREATE_OPERATION, now),
                secrets=self._process_secrets,
            )

        return self._mutate(cipher, mutation, 201, act)

    def set_value(
        self, principal: Principal, name: str, request: CredentialValueRequest, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Write the next revision of a credential with the whole new set of fields.

        Raises:
            ServiceAPIError: ``503 credential-key-not-configured``, ``422 credential-fields-invalid``,
                ``404 credential-not-found``, or a refusal of the key.
        """
        values = request.values()
        register_secret_values(values.values())
        cipher = self._require_cipher()
        _require_field_set(values)
        mutation = _Mutation(principal, idempotency_key, SET_VALUE_OPERATION, name, dict(values))

        def act(now: datetime) -> StoredCredential:
            return self._access.projection.change_stored_credential_value(
                name=name,
                fields=tuple(values),
                encrypt=_encrypt(cipher, values),
                actor=principal.actor,
                now=now,
                event_for=_accepted(CREDENTIAL_VALUE_CHANGED, principal, SET_VALUE_OPERATION, now),
                secrets=self._process_secrets,
            )

        return self._mutate(cipher, mutation, 200, act)

    def describe(
        self, principal: Principal, name: str, request: DescribeCredentialRequest, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Replace the description of a credential; its revision stays.

        Raises:
            ServiceAPIError: ``503 credential-key-not-configured``, ``422 secret-parameter-refused``,
                ``404 credential-not-found``, or a refusal of the key.
        """
        cipher = self._require_cipher()
        self._require_safe_description(principal, DESCRIBE_OPERATION, name, request.description)
        mutation = _Mutation(principal, idempotency_key, DESCRIBE_OPERATION, name, {"description": request.description})

        def act(now: datetime) -> StoredCredential:
            return self._access.projection.set_stored_credential_description(
                name=name,
                description=request.description,
                actor=principal.actor,
                now=now,
                event_for=_accepted(CREDENTIAL_UPDATED, principal, DESCRIBE_OPERATION, now),
                secrets=self._process_secrets,
            )

        return self._mutate(cipher, mutation, 200, act)

    def delete(self, principal: Principal, name: str, idempotency_key: str) -> tuple[int, dict[str, Any]]:
        """Delete a credential that nothing current names, and answer ``204`` with an empty body.

        The run records and the older versions that name the credential keep its name.

        Raises:
            ServiceAPIError: ``503 credential-key-not-configured``, ``404 credential-not-found``,
                ``409 credential-in-use`` with the configurations and the schedules that name
                the credential in ``details``, or a refusal of the key.
        """
        cipher = self._require_cipher()
        mutation = _Mutation(principal, idempotency_key, DELETE_OPERATION, name, {})

        def act(now: datetime) -> StoredCredential:
            return self._access.projection.delete_stored_credential(
                name=name,
                event_for=_accepted(CREDENTIAL_DELETED, principal, DELETE_OPERATION, now),
                secrets=self._process_secrets,
            )

        return self._mutate(cipher, mutation, 204, act, answer=_no_content)

    # ------------------------------------------------------------------
    # Release to a worker
    # ------------------------------------------------------------------

    def _authorize_release(
        self, claim: ReleaseClaim, *, uses: Sequence[CredentialUse] = (), event: AuditEvent | None = None
    ) -> None:
        if not self._access.projection.authorize_credential_release(
            claim, uses=uses, event=event, secrets=self._process_secrets
        ):
            raise ServiceAPIError(403, CLAIM_PROOF_REFUSED, "This credential release requires the active claim proof.")

    def release(
        self, principal: Principal, run_id: str, request: ReleaseCredentialsRequest, *, proof: SecretStr | None = None
    ) -> ReleasedCredentials:
        """Return the values of the blocks that the stage of one claimed execution needs.

        The caller is the ``worker`` account: the route checks it. Every check of every block
        passes before a value is decrypted. Only the fields the block needs are returned. A
        repeated call answers again and replaces the rows of the execution.

        Raises:
            ServiceAPIError: ``404 run-not-found``; ``409 execution-not-in-progress``;
                ``422 credential-not-found``, ``422 credential-field-missing`` or
                ``422 credential-method-unknown``, each with the block; ``422
                credential-format-removed``; ``500
                credential-undecryptable``; ``500 configuration-version-unavailable``; ``503
                credential-key-not-configured`` when a block names a credential and no key is set.
                No refusal holds a value.
        """
        projection = self._access.projection
        run = projection.lookup_run(run_id).value
        if run is None:
            raise ServiceAPIError(404, "run-not-found", _RUN_NOT_FOUND_MESSAGE)
        execution = _execution_in_progress(run, request.flow_run_id)
        assert execution.claiming_worker_id is not None
        claim = ReleaseClaim(
            run_id, execution.claiming_worker_id, verifier(proof) if proof else None, request.flow_run_id
        )
        self._authorize_release(claim)
        stage = cast("CredentialStage", execution.purpose)
        named = list(starmap(self._checked_block, self._named(run, stage)))
        named = [entry for entry in named if entry is not None]
        if not named:
            return ReleasedCredentials(run_id=run_id, blocks={})
        cipher = self._require_cipher()
        now = self._access.now()
        blocks: dict[str, ReleasedBlock] = {}
        uses: list[CredentialUse] = []
        for entry in named:
            credential = entry.credential
            blocks[entry.block] = ReleasedBlock(
                name=credential.name,
                revision=credential.current_revision,
                fields=self._decrypted(cipher, entry, run_id=run_id),
            )
            uses.append(
                CredentialUse(
                    run_id=run_id,
                    flow_run_id=request.flow_run_id,
                    stage=stage,
                    block=entry.block,
                    credential_id=credential.credential_id,
                    credential_name=credential.name,
                    revision=credential.current_revision,
                    released_at=now,
                )
            )
        event = credentials_released_event(
            actor=principal.actor,
            operation=RELEASE_OPERATION,
            run_id=run_id,
            config_id=run.config_id,
            registry_version=run.registry_version,
            released=[(use.credential_name, use.revision) for use in uses],
            created_at=now,
        )
        # The rows and the event hold names, identifiers and revisions only. They are redacted
        # with the secrets of the process, not with the values just decrypted: a name that
        # equals a value, such as a username, must stay intact.
        self._authorize_release(claim, uses=uses, event=event)
        logger.info(
            "credential.released",
            run_id=run_id,
            flow_run_id=request.flow_run_id,
            stage=stage,
            credentials=[
                {"block": use.block, "name": use.credential_name, "revision": use.revision}
                for use in sorted(uses, key=lambda use: use.block)
            ],
        )
        return ReleasedCredentials(run_id=run_id, blocks=blocks)

    def release_build_access(
        self,
        principal: Principal,
        build_job_id: str,
        request: ReleaseBuildAccessRequest,
        *,
        proof: SecretStr | None = None,
    ) -> ReleasedBuildAccess:
        """Return the token of the adapter source of one build job, when it has one.

        The caller is the ``worker`` account: the route checks it. The job must be ``building``
        and taken by ``request.worker_identity``. Each value comes with the address stored with it,
        and the worker sends it to no other address (FR-069). Every value is decrypted before any is
        answered, and each is added to the redaction registry of the request.

        In prebuilt-only mode the route refuses every job, a check included, so its worker ends it
        ``failed`` with ``adapter-source-builds-disabled`` before any download (FR-068a, FR-069).

        Raises:
            ServiceAPIError: ``404 adapter-build-not-found``; ``409 adapter-build-not-in-progress``;
                ``422 adapter-source-builds-disabled`` in prebuilt-only mode;
                ``422 adapter-source-not-found`` when the adapter source of the job is gone or has
                another address; ``500 adapter-access-undecryptable`` with ``details.kind`` and the
                name or the address; ``503 credential-key-not-configured`` when a value is stored and
                no key is set. No refusal holds a value.
        """
        projection = self._access.projection
        job = projection.read_build_job(build_job_id)
        if job is None:
            raise ServiceAPIError(404, "adapter-build-not-found", _BUILD_NOT_FOUND_MESSAGE)
        if job.state != "building" or job.worker_identity != request.worker_identity:
            raise ServiceAPIError(409, "adapter-build-not-in-progress", _BUILD_NOT_IN_PROGRESS_MESSAGE)
        claim = ReleaseClaim(build_job_id, request.worker_identity, verifier(proof) if proof else None)
        self._authorize_release(claim)
        if not self._source_builds:
            logger.warning("adapter.build_access_refused", build_job_id=build_job_id, cause=BUILDS_DISABLED_CODE)
            raise ServiceAPIError(422, BUILDS_DISABLED_CODE, BUILDS_DISABLED_MESSAGE)
        source = self._build_source(job)
        cipher = self._require_cipher() if source is not None and source.token is not None else None
        try:
            token = None if source is None or cipher is None else token_of(cipher, source)
        except AccessValueUndecryptableError as error:
            logger.warning(
                "adapter.build_access_undecryptable",
                build_job_id=build_job_id,
                kind=error.kind,
                subject=error.subject,
                cause=error.reason,
            )
            raise ServiceAPIError(
                500,
                "adapter-access-undecryptable",
                _ACCESS_UNDECRYPTABLE_MESSAGE.format(what=f"the token of the adapter source {error.subject!r}"),
                details={"kind": error.kind, "name": error.subject},
            ) from None
        released = ReleasedBuildAccess(
            build_job_id=build_job_id,
            adapter_source=None
            if source is None
            else ReleasedSource(name=source.name, address=source.address, token=token),
        )
        now = self._access.now()
        self._authorize_release(
            claim,
            event=adapter_access_event(
                ADAPTER_BUILD_ACCESS_RELEASED,
                actor=principal.actor,
                operation=BUILD_ACCESS_RELEASE_OPERATION,
                sources=() if source is None else (source.name,),
                build_job_id=build_job_id,
                created_at=now,
            ),
        )
        logger.info(
            "adapter.build_access_released",
            build_job_id=build_job_id,
            worker_identity=request.worker_identity,
            adapter_source=None if source is None else source.name,
            token_set=token is not None,
        )
        return released

    def _build_source(self, job: BuildJob) -> AdapterSource | None:
        """Return the adapter source of a job of an adapter source, with the address that the job recorded.

        Raises:
            ServiceAPIError: ``422 adapter-source-not-found``.
        """
        if job.source_kind != "adapter-source" or job.adapter_source_name is None:
            return None
        source = self._access.projection.read_adapter_source(job.adapter_source_name)
        if source is None or source.address != job.adapter_source_address:
            raise ServiceAPIError(
                422,
                "adapter-source-not-found",
                _BUILD_SOURCE_MISSING_MESSAGE,
                details={"name": job.adapter_source_name},
            )
        return source

    def proposed_change_states(self, schedule_id: str) -> ProposedChangeStates:
        """Return the state in Infrahub of each earlier proposed change of a schedule, by its run.

        The caller is the ``worker`` account: the route checks it. The rows are the ``pending``
        and ``open`` branch rows of the schedule that have a proposed change, the rows that
        the admission of a scheduled start reads. The token is decrypted here, added to the
        redaction registry of the request, used for the reads on ``main``, and returned in no
        answer. The address is the one of the stored version: a registered package pins the
        Infrahub client to it, so no variable of this process changes the address or the token.

        Raises:
            ServiceAPIError: ``404 schedule-not-found``; ``500
                configuration-version-unavailable``; ``422 credential-format-removed``;
                ``422 destination-credential-not-named``
                when the destination names no stored credential or needs no field of one;
                ``422 credential-not-found``, ``422 credential-field-missing``, ``422
                credential-method-unknown``, ``500 credential-undecryptable`` and ``503
                credential-key-not-configured`` as the release; ``424
                proposed-change-read-failed`` with ``details.failure``, the failure class of
                the read, never the text of its error. No refusal holds a value.
        """
        projection = self._access.projection
        schedule = projection.lookup_schedule(schedule_id).value
        if schedule is None:
            raise ServiceAPIError(404, "schedule-not-found", _SCHEDULE_NOT_FOUND_MESSAGE)
        version = projection.lookup_configuration_version(schedule.config_id, schedule.registry_version).value
        if version is None:
            raise ServiceAPIError(500, "configuration-version-unavailable", _SCHEDULE_VERSION_UNAVAILABLE_MESSAGE)
        try:
            package = parse_stored_configuration_package(version.declared_content).package
        except ConfigurationPackageParseError as error:
            # The parse error can quote the declared content; the answer names the fact only.
            raise stored_version_refusal(error, _SCHEDULE_VERSION_UNAVAILABLE_MESSAGE) from None
        name = package.configuration.destination.credential
        entry = None if name is None else self._checked_block("destination", name, package)
        if entry is None:
            # Refused before any client is built: without a stored token, the client would
            # read a token from the variables of this process.
            raise ServiceAPIError(422, "destination-credential-not-named", _DESTINATION_CREDENTIAL_NOT_NAMED_MESSAGE)
        branches = [
            row
            for row in projection.schedule_branches(schedule_id, states=_EARLIER_BRANCH_STATES)
            if row.proposed_change_id is not None
        ]
        if not branches:
            return ProposedChangeStates(states={})
        fields = self._decrypted(self._require_cipher(), entry, schedule_id=schedule_id)
        states: dict[str, str] = {}
        try:
            instance = resolve_runtime_instance(
                package,
                directory=_NO_CONFIGURATION_DIRECTORY,
                resolve_source_credentials=False,
                released={"destination": fields},
                declarations=_DECLARATIONS,
            )
            client = branch_review.build_client(instance.destination.settings or {}, branch_review.DEFAULT_BRANCH)
            for row in branches:
                assert row.proposed_change_id is not None
                states[row.run_id] = branch_review.read_proposed_change(
                    client, row.proposed_change_id, branch=branch_review.DEFAULT_BRANCH
                )
        except (*branch_review.BRANCH_REVIEW_ERRORS, CredentialConfigurationError) as error:
            # Only the class leaves this function: the text of the error can name the address.
            failure = failure_class(error, declarations=_DECLARATIONS)
            logger.warning(
                "schedule.proposed_change_read_failed",
                schedule_id=schedule_id,
                name=entry.credential.name,
                failure=failure,
                error_type=type(error).__name__,
            )
            raise ServiceAPIError(
                424, "proposed-change-read-failed", _PROPOSED_CHANGE_READ_FAILED_MESSAGE, details={"failure": failure}
            ) from None
        logger.info(
            "credential.used_for_proposed_change_read",
            schedule_id=schedule_id,
            name=entry.credential.name,
            revision=entry.credential.current_revision,
            proposed_changes=len(states),
        )
        return ProposedChangeStates(states=states)

    def _named(
        self, run: ProductRun, stage: CredentialStage
    ) -> list[tuple[CredentialBlock, str, ConfigurationPackage, str]]:
        """Return the blocks of the stage that name a credential, read from the run's stored version.

        Each entry holds the block, the credential name, the package and the run.

        The stored version is the source: the names are part of its declared content, which the
        package checksum covers. A run without a registered version names no stored credential.
        """
        if run.config_id is None or run.registry_version is None:
            return []
        version = self._access.projection.lookup_configuration_version(run.config_id, run.registry_version).value
        if version is None:
            raise ServiceAPIError(500, "configuration-version-unavailable", _VERSION_UNAVAILABLE_MESSAGE)
        try:
            package = parse_stored_configuration_package(version.declared_content).package
        except ConfigurationPackageParseError as error:
            # The parse error can quote the declared content; the answer names the fact only.
            raise stored_version_refusal(error, _VERSION_UNAVAILABLE_MESSAGE) from None
        named: list[tuple[CredentialBlock, str, ConfigurationPackage, str]] = []
        for block in STAGE_BLOCKS[stage]:
            name = getattr(package.configuration, block).credential
            if name is not None:
                named.append((block, name, package, run.run_id))
        return named

    def _checked_block(
        self,
        block: CredentialBlock,
        name: str,
        package: ConfigurationPackage,
        run_id: str | None = None,
    ) -> _BlockCredential | None:
        """Return the block with its credential and the fields it needs, or ``None`` when it needs none.

        The fields come from the declaration of the adapter version that the run ``run_id``
        recorded when it loaded its adapter (spec 031, research R12), through
        ``declarations_of_configuration``. The worker loads the adapter before it asks for the
        credentials, so a release for a plan or a sync reads the declaration of the adapter
        version that the run uses. Without ``run_id``, and for a run that recorded none, the
        fields come from the adapter version that the configuration ``config_id`` uses.

        Raises:
            ServiceAPIError: ``422 credential-not-found``, ``422 credential-field-missing`` or
                ``422 credential-method-unknown``. The details name the block, the credential
                and the missing fields, never a value.
        """
        adapter = getattr(package.configuration, block)
        declarations = declarations_of_configuration(
            self._access.projection, package.configuration.source.name, run_id=run_id, fallback=_DECLARATIONS
        )
        try:
            needed = credential_field_map(adapter.name, adapter.settings or {}, declarations=declarations).fields
        except UnknownCredentialMethodError:
            # An adapter without a capability declaration is not caught: registration refuses
            # it, so a stored version cannot name one.
            raise ServiceAPIError(
                422,
                "credential-method-unknown",
                _METHOD_UNKNOWN_MESSAGE.format(block=block),
                details={"block": block, "name": name},
            ) from None
        if not needed:
            return None
        credential = self._access.projection.lookup_stored_credential(name)
        if credential is None:
            raise _block_credential_not_found(block, name)
        missing = sorted(set(needed) - set(credential.fields))
        if missing:
            raise ServiceAPIError(
                422,
                "credential-field-missing",
                _FIELD_MISSING_MESSAGE.format(block=block, name=name, fields=", ".join(missing)),
                details={"block": block, "name": name, "fields": missing},
            )
        return _BlockCredential(block=block, credential=credential, fields=tuple(sorted(needed)))

    def _decrypted(self, cipher: CredentialCipher, entry: _BlockCredential, **context: str) -> dict[str, str]:
        """Return the needed fields of the current revision; the cipher adds each value to the request's registry.

        ``context`` names what the values are for in a log line: the run, or the schedule.

        Raises:
            ServiceAPIError: ``500 credential-undecryptable``, or ``422 credential-not-found``
                when the credential was deleted since it was checked.
        """
        credential = entry.credential
        stored = self._access.projection.lookup_stored_credential_revision(
            credential.credential_id, credential.current_revision
        )
        if stored is None:
            raise _block_credential_not_found(entry.block, credential.name)
        try:
            values = cipher.decrypt(
                credential.credential_id,
                stored.revision,
                key_id=stored.key_id,
                nonce=stored.nonce,
                ciphertext=stored.ciphertext,
            )
        except CredentialDecryptionError as error:
            logger.warning(
                "credential.undecryptable",
                **context,
                block=entry.block,
                name=credential.name,
                revision=stored.revision,
                cause=error.reason,
            )
            raise _undecryptable(entry.block, credential.name) from None
        if any(field not in values for field in entry.fields):
            # The encrypted value does not hold a field its record lists.
            logger.warning(
                "credential.undecryptable",
                **context,
                block=entry.block,
                name=credential.name,
                revision=stored.revision,
                cause="malformed-value",
            )
            raise _undecryptable(entry.block, credential.name)
        return {field: values[field] for field in entry.fields}

    # ------------------------------------------------------------------
    # The steps of a change
    # ------------------------------------------------------------------

    def _require_cipher(self) -> CredentialCipher:
        if self._cipher is None:
            raise ServiceAPIError(503, "credential-key-not-configured", KEY_NOT_CONFIGURED_MESSAGE)
        return self._cipher

    def _require_safe_description(self, principal: Principal, operation: str, name: str, description: str) -> None:
        """Refuse a description that holds a secret the process knows, a submitted value or a token prefix."""
        if description and not self._access.accepts_free_text(description):
            self._record_refusal(principal, operation, outcome="refused-secret-parameter", name=name)
            raise ServiceAPIError(422, "secret-parameter-refused", DESCRIPTION_REFUSED_MESSAGE)

    def _record_refusal(
        self,
        principal: Principal,
        operation: str,
        *,
        outcome: str,
        cause: str | None = None,
        name: str | None = None,
    ) -> None:
        event = credential_event(
            CREDENTIAL_REFUSED,
            actor=principal.actor,
            operation=operation,
            name=name,
            outcome=outcome,
            cause=cause,
            created_at=self._access.now(),
        )
        self._access.projection.record_audit(event, secrets=self._process_secrets)

    def _mutate(
        self,
        cipher: CredentialCipher,
        mutation: _Mutation,
        status: int,
        act: Callable[[datetime], StoredCredential],
        *,
        answer: Callable[[StoredCredential], dict[str, Any]] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Run one change under its idempotency key and return its answer, or the stored answer of a repeat.

        The answer is the credential resource, or what ``answer`` builds from the credential.
        """
        projection = self._access.projection
        secrets = self._process_secrets
        now = self._access.now()
        fingerprint = cipher.request_fingerprint(
            canonical_json_bytes({"operation": mutation.operation, "name": mutation.name, "body": mutation.content})
        )
        receipt = MutationReceipt(
            receipt_id=f"m-{uuid4().hex}",
            actor=mutation.principal.actor,
            key_digest=sha256(mutation.idempotency_key.encode()).hexdigest(),
            operation=mutation.operation,
            request_fingerprint=fingerprint,
            reason=None,
            resource_kind="credential",
            resource_id=mutation.name,
            created_at=now,
            updated_at=now,
        )
        existing = projection.lookup_mutation(receipt.actor, receipt.key_digest).value
        if existing is not None:
            _require_matching(existing, receipt)
            if existing.state == "accepted":
                assert existing.response_status is not None
                assert existing.response_body is not None
                return existing.response_status, existing.response_body
        stored, _created = projection.reserve_mutation(receipt, secrets=secrets)
        _require_matching(stored, receipt)
        if stored.state == "accepted" or not projection.claim_mutation(stored.receipt_id, secrets=secrets):
            raise ServiceAPIError(409, "idempotency-in-progress", _IN_PROGRESS_MESSAGE, mutation_id=stored.receipt_id)
        try:
            credential = act(now)
        except CredentialNameTakenError:
            projection.release_mutation(stored.receipt_id, secrets=secrets)
            raise ServiceAPIError(409, "credential-exists", _EXISTS_MESSAGE.format(name=mutation.name)) from None
        except StoredCredentialNotFoundError:
            projection.release_mutation(stored.receipt_id, secrets=secrets)
            raise _not_found(mutation.name) from None
        except CredentialInUseError as in_use:
            # The receipt is released, so the same key deletes once nothing names the credential.
            projection.release_mutation(stored.receipt_id, secrets=secrets)
            raise ServiceAPIError(
                409,
                "credential-in-use",
                _IN_USE_MESSAGE.format(name=mutation.name),
                details={"configurations": list(in_use.configurations), "schedules": list(in_use.schedules)},
            ) from None
        except StoredCredentialInvalidError:
            # The checks above hold every rule of the store; this answers a rule added there later.
            projection.release_mutation(stored.receipt_id, secrets=secrets)
            raise ServiceAPIError(422, "credential-fields-invalid", FIELDS_INVALID_MESSAGE) from None
        except Exception:
            projection.release_mutation(stored.receipt_id, secrets=secrets)
            raise
        completed = projection.complete_mutation(
            stored.receipt_id,
            response_status=status,
            response_body=(answer or _resource_answer)(credential),
            flow_run_id=None,
            secrets=secrets,
        )
        logger.info(
            "credential changed",
            operation=mutation.operation,
            credential=credential.name,
            revision=credential.current_revision,
        )
        assert completed.response_status is not None
        assert completed.response_body is not None
        return completed.response_status, completed.response_body


_UNREADABLE_FOR_SCHEMA_READ: Final = "the stored credential of the destination cannot be read"


def destination_credential_values(
    service: RunService, cipher: CredentialCipher | None
) -> Callable[[str], dict[str, str]]:
    """Return the function that reads the fields of a stored credential for the destination schema read.

    The Sync API reads the destination schema when it validates a registered version with a
    branch. A destination that names a stored credential needs its token for that read (spec
    027, FR-004). The function decrypts the current revision in the process of the Sync API.
    ``CredentialCipher.decrypt`` adds each value to the redaction registry of the request
    before it returns it, so the function must run inside a request. The values go to the read
    and into no answer.

    The function raises ``DestinationSchemaReadError`` with the reason ``credentials`` when no
    key is configured, the credential does not exist, or its value cannot be decrypted with
    the current key. Validation reports that as a finding, not as a server error.
    """

    def decrypted(name: str) -> dict[str, str] | str:
        """Return the fields of the current revision, or the cause that it cannot be read."""
        if cipher is None:
            return "key-not-configured"
        projection = service.accounts.projection
        credential = projection.lookup_stored_credential(name)
        stored = (
            None
            if credential is None
            else projection.lookup_stored_credential_revision(credential.credential_id, credential.current_revision)
        )
        if credential is None or stored is None:
            return "credential-not-found"
        try:
            return cipher.decrypt(
                credential.credential_id,
                stored.revision,
                key_id=stored.key_id,
                nonce=stored.nonce,
                ciphertext=stored.ciphertext,
            )
        except CredentialDecryptionError as error:
            return error.reason

    def read(name: str) -> dict[str, str]:
        values = decrypted(name)
        if isinstance(values, str):
            logger.warning("credential.unreadable_for_schema_read", name=name, cause=values)
            raise DestinationSchemaReadError(_UNREADABLE_FOR_SCHEMA_READ, reason="credentials")
        return values

    return read


def _execution_in_progress(run: ProductRun, flow_run_id: str) -> PrefectExecutionLink:
    """Return the execution of the run that a worker claimed and that has not ended.

    The row of the execution decides, not the phase of the run: a run that has a finished plan
    and a running apply has one execution in progress, the apply.

    Raises:
        ServiceAPIError: ``409 execution-not-in-progress``.
    """
    for link in run.prefect_executions:
        if (
            link.flow_run_id == flow_run_id
            and link.claimed_at is not None
            and link.claiming_worker_id is not None
            and link.terminal_at is None
            and link.purpose in STAGE_BLOCKS
        ):
            return link
    raise ServiceAPIError(409, "execution-not-in-progress", _NOT_IN_PROGRESS_MESSAGE, run_id=run.run_id)


def _block_credential_not_found(block: str, name: str) -> ServiceAPIError:
    return ServiceAPIError(
        422,
        "credential-not-found",
        _BLOCK_CREDENTIAL_NOT_FOUND_MESSAGE.format(block=block, name=name),
        details={"block": block, "name": name},
    )


def _undecryptable(block: str, name: str) -> ServiceAPIError:
    return ServiceAPIError(
        500,
        "credential-undecryptable",
        _UNDECRYPTABLE_MESSAGE.format(block=block, name=name),
        details={"block": block, "name": name},
    )


def _require_field_set(values: dict[str, str]) -> None:
    """Refuse a set of fields outside the three allowed sets, or a value outside the rules (FR-013).

    Raises:
        ServiceAPIError: ``422 credential-fields-invalid``; the message repeats no value.
    """
    if not is_credential_field_set(values) or not all(_valid_value(value) for value in values.values()):
        raise ServiceAPIError(422, "credential-fields-invalid", FIELDS_INVALID_MESSAGE)


def _require_matching(stored: MutationReceipt, requested: MutationReceipt) -> None:
    if (stored.resource_kind, stored.operation, stored.request_fingerprint) != (
        requested.resource_kind,
        requested.operation,
        requested.request_fingerprint,
    ):
        raise ServiceAPIError(409, "idempotency-conflict", _IDEMPOTENCY_CONFLICT_MESSAGE, mutation_id=stored.receipt_id)


def _resource_answer(credential: StoredCredential) -> dict[str, Any]:
    return credential_resource(credential).model_dump(mode="json")


def _no_content(credential: StoredCredential) -> dict[str, Any]:
    """Return the stored answer of a deletion: ``204`` has no body, so the receipt holds an empty one."""
    del credential
    return {}


def _not_found(name: str) -> ServiceAPIError:
    return ServiceAPIError(404, "credential-not-found", _NOT_FOUND_MESSAGE.format(name=name))


def _encrypt(cipher: CredentialCipher, values: dict[str, str]) -> Callable[[str, int], tuple[str, bytes, bytes]]:
    """Return the callable the store calls with the credential identifier and revision, inside its transaction."""

    def encrypt(credential_id: str, revision: int) -> tuple[str, bytes, bytes]:
        encrypted = cipher.encrypt(credential_id, revision, values)
        return encrypted.key_id, encrypted.nonce, encrypted.ciphertext

    return encrypt


def _accepted(
    event_type: str, principal: Principal, operation: str, now: datetime
) -> Callable[[StoredCredential], AuditEvent]:
    """Return the builder of the event of an accepted change, which the store writes with the change."""

    def build(credential: StoredCredential) -> AuditEvent:
        return credential_event(
            event_type,
            actor=principal.actor,
            operation=operation,
            name=credential.name,
            revision=credential.current_revision,
            created_at=now,
        )

    return build
