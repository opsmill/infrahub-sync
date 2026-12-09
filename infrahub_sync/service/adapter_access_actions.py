"""The actions of adapter sources (spec 031, FR-072, FR-072a).

``adapter_access_routes`` mounts the routes; each route calls one method of ``AdapterAccessActions``.
``adapter_access_models`` holds the request and answer models.

Rights: every route needs ``manage-adapter-sources``, which administrators hold, the reads included. The check runs
in a route dependency, so a caller without it is refused before the request body is checked, and
the refusal is recorded.

Values: a token of an adapter source is encrypted with the key of stored credentials before the
store receives it. Its ciphertext is bound to its name and address through the associated data of
the cipher (:func:`source_binding`). The action adds the token to the redaction registry before
any other check. No answer, event, receipt or log line holds it.

A change of ``INFRAHUB_SYNC_ENCRYPTION_KEY`` is not supported (operator documentation). A row written
under another key keeps answering the reads; its value is refused at the release with
``adapter-access-undecryptable`` before any decryption, as a stored credential is, and an
administrator sets it again (critique E8).

Idempotency: every change takes ``Idempotency-Key``. Its receipt stores the answer, which holds no
value, and a keyed fingerprint of the request (``CredentialCipher.request_fingerprint``): an unkeyed
digest of a short password could be reversed by trying candidates. A refusal releases the receipt.
The transaction of the change also stores the answer on the receipt (spec 037), so a repeat with the
same key returns that answer, also after the process stopped before it answered. A process that stops
before the commit leaves the receipt claimed: once the claim is older than the reclaim age, a repeat
claims it again and makes the change. A first attempt that reaches its transaction after such a
reclaim writes nothing and answers ``409 idempotency-in-progress``.

Audit: each accepted change writes one event in the transaction of the change; each refusal writes
``adapter.source_refused`` with its code in ``cause``.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import TYPE_CHECKING, Any, Final, Literal
from urllib.parse import urlsplit
from uuid import uuid4

import structlog

from infrahub_sync.account_roles import Permission
from infrahub_sync.execution import LiveSecretValues, register_secret_values
from infrahub_sync.plan.canonical import canonical_json_bytes
from infrahub_sync.product_store import (
    AdapterSourceExistsError,
    AdapterSourceNotFoundError,
    EncryptedValue,
    MutationReceipt,
    ReceiptAnswer,
    ReceiptClaimLostError,
)

from .adapter_access_models import (
    AdapterSourceItem,
    AdapterSourceList,
)
from .credential_crypto import CredentialDecryptionError
from .events import (
    ADAPTER_SOURCE_CREATED,
    ADAPTER_SOURCE_DELETED,
    ADAPTER_SOURCE_REFUSED,
    ADAPTER_SOURCE_TOKEN_CHANGED,
    adapter_access_event,
)
from .service import ServiceAPIError
from .settings import ENCRYPTION_KEY_ENV

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from datetime import datetime

    from infrahub_sync.product_store import AdapterSource, AuditEvent

    from .adapter_access_models import (
        AdapterSourceTokenRequest,
        CreateAdapterSourceRequest,
    )
    from .auth import Principal
    from .credential_crypto import CredentialCipher
    from .service import AccountAccess, RunService

logger = structlog.get_logger(__name__)

READ_SOURCES_OPERATION: Final = "adapter-source-read"
CREATE_SOURCE_OPERATION: Final = "adapter-source-create"
SET_SOURCE_TOKEN_OPERATION: Final = "adapter-source-set-token"
DELETE_SOURCE_OPERATION: Final = "adapter-source-delete"
_SOURCE_RESOURCE_KIND: Final = "adapter_source"
# The prefixes of the associated data of a ciphertext: what it is, and the address it goes to.
_SOURCE_BINDING: Final = "adapter-source"
_BINDING_REVISION: Final = 1
_MALFORMED: Final = "malformed-value"
_TOKEN_FIELD: Final = "token"

FORBIDDEN_MESSAGE = "adapter source administration requires an administrator"
KEY_NOT_CONFIGURED_MESSAGE = (
    f"{ENCRYPTION_KEY_ENV} is not set, so the Sync API cannot store an access value; "
    "the operator of the Sync API sets it"
)
_IDEMPOTENCY_CONFLICT_MESSAGE = "Idempotency-Key was already used by this actor for different content"
_IN_PROGRESS_MESSAGE = "the matching request is still being processed"
_SOURCE_ADDRESS_INVALID_MESSAGE = (
    "the address of an adapter source must be an https:// address with a host, and with no user, no password, "
    "no query and no fragment; the token is a field of its own"
)
_SOURCE_TOKEN_INVALID_MESSAGE = "a token holds printable characters only"
_SOURCE_EXISTS_MESSAGE = (
    "an adapter source already has the name {name!r}; change its token with `adapters sources set-token`, or "
    "delete it and create another to change its address"
)
_SOURCE_NOT_FOUND_MESSAGE = "no adapter source has the name {name!r}"

AccessKind = Literal["adapter-source"]


class AccessValueUndecryptableError(RuntimeError):
    """An adapter source token cannot be decrypted with the current key. The message holds no value."""

    def __init__(self, kind: AccessKind, subject: str, reason: str) -> None:
        super().__init__(
            f"the token of the adapter source {subject!r} cannot be decrypted with the current key; "
            "an administrator sets it again"
        )
        self.kind: AccessKind = kind
        self.subject = subject
        self.reason = reason


def address_refusal(address: str) -> str | None:  # noqa: PLR0911  # pylint: disable=too-many-return-statements  # one return for each reason
    """Return why an adapter source address is refused, or ``None``.

    An address is accepted when it is ``https://`` with a host, and holds no user, no password, no
    query, no fragment, no space and no control character (FR-068, FR-072). The reason never quotes
    the address.
    """
    if not address.isprintable() or any(character.isspace() for character in address):
        return "control-character"
    try:
        parts = urlsplit(address)
        port = parts.port
    except ValueError:
        return "unreadable"
    del port
    if parts.scheme.lower() != "https":
        return "not-https"
    if not parts.hostname:
        return "no-host"
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return "user-or-password"
    if parts.query or parts.fragment or "?" in address or "#" in address:
        return "query-or-fragment"
    return None


def source_binding(name: str, address: str) -> str:
    """Return the identifier that binds the ciphertext of a token to its adapter source and its address."""
    return f"{_SOURCE_BINDING}|{name}|{address}"


def encrypt_value(cipher: CredentialCipher, binding: str, field: str, value: str) -> EncryptedValue:
    """Encrypt one value for ``binding`` with the key of stored credentials."""
    encrypted = cipher.encrypt(binding, _BINDING_REVISION, {field: value})
    return EncryptedValue(key_id=encrypted.key_id, nonce=encrypted.nonce, ciphertext=encrypted.ciphertext)


def _decrypted(
    cipher: CredentialCipher, binding: str, stored: EncryptedValue, *, kind: AccessKind, subject: str
) -> dict[str, str]:
    """Return the fields of one encrypted value, after the cipher added each to the redaction registry.

    Raises:
        AccessValueUndecryptableError: the key identifier is not the current key's (checked before
            any decryption), or the ciphertext does not authenticate for ``binding``.
        NoRedactionScopeError: no redaction registry is bound.
    """
    try:
        return cipher.decrypt(
            binding, _BINDING_REVISION, key_id=stored.key_id, nonce=stored.nonce, ciphertext=stored.ciphertext
        )
    except CredentialDecryptionError as error:
        raise AccessValueUndecryptableError(kind, subject, error.reason) from None


def decrypt_value(
    cipher: CredentialCipher, binding: str, field: str, stored: EncryptedValue, *, kind: AccessKind, subject: str
) -> str:
    """Return the one value of an encrypted value, after the cipher added it to the redaction registry.

    Raises:
        AccessValueUndecryptableError: the value cannot be decrypted with the current key, or the
            decrypted text does not hold ``field`` alone.
        NoRedactionScopeError: no redaction registry is bound.
    """
    values = _decrypted(cipher, binding, stored, kind=kind, subject=subject)
    if set(values) != {field}:
        raise AccessValueUndecryptableError(kind, subject, "malformed-value")
    return values[field]


def token_of(cipher: CredentialCipher, source: AdapterSource) -> str | None:
    """Return the token of an adapter source, or ``None`` for a public repository.

    Raises:
        AccessValueUndecryptableError: the token cannot be decrypted with the current key.
    """
    if source.token is None:
        return None
    return decrypt_value(
        cipher,
        source_binding(source.name, source.address),
        _TOKEN_FIELD,
        source.token,
        kind="adapter-source",
        subject=source.name,
    )


def adapter_source_item(source: AdapterSource) -> AdapterSourceItem:
    """Return the answer of one adapter source: its name, its address and whether a token is set; never the token."""
    return AdapterSourceItem(
        name=source.name,
        address=source.address,
        token_set=source.token is not None,
        created_by=source.created_by,
        created_at=source.created_at,
        updated_by=source.updated_by,
        updated_at=source.updated_at,
    )


def _valid_value(value: str | None) -> bool:
    return value is None or value.isprintable()


@dataclass(frozen=True)
class _Mutation:
    """One change: who sent it, its key, its operation, what it changes and the content of the request."""

    principal: Principal
    idempotency_key: str
    operation: str
    resource_kind: str
    resource_id: str
    content: dict[str, Any]


class AdapterAccessActions:
    """The adapter source actions over the store of a ``RunService``.

    ``cipher`` is ``None`` when the application was built without ``INFRAHUB_SYNC_ENCRYPTION_KEY``,
    which only a test does: the reads answer, and every change answers ``503
    credential-key-not-configured``.
    """

    def __init__(self, service: RunService, cipher: CredentialCipher | None) -> None:
        self._service = service
        self._cipher = cipher

    @property
    def _access(self) -> AccountAccess:
        return self._service.accounts

    @property
    def _secrets(self) -> tuple[str, ...]:
        """Return the secrets of the process, without the values that this request registered.

        The receipt, the answer and the event hold only text that the service wrote: addresses that
        passed :func:`address_refusal`, names, user names, identifiers and times. Redacting them
        with the values of the request would corrupt an address that holds a text equal to a value.
        """
        secrets = self._access.secrets
        return secrets.fixed if isinstance(secrets, LiveSecretValues) else tuple(secrets)

    # ------------------------------------------------------------------
    # Rights
    # ------------------------------------------------------------------

    def require_permission(self, principal: Principal, operation: str) -> None:
        """Refuse a caller that does not hold ``manage-adapter-sources``, and record the refusal.

        Raises:
            ServiceAPIError: ``403 forbidden``.
        """
        if Permission.MANAGE_ADAPTER_SOURCES in principal.permissions:
            return
        self._record_refusal(
            principal, operation, outcome="refused-authorization", cause=Permission.MANAGE_ADAPTER_SOURCES.value
        )
        raise ServiceAPIError(403, "forbidden", FORBIDDEN_MESSAGE)

    # ------------------------------------------------------------------
    # The adapter sources
    # ------------------------------------------------------------------

    def list_sources(self) -> AdapterSourceList:
        """Return every adapter source by name, with whether a token is set and no token."""
        return AdapterSourceList(
            items=[adapter_source_item(source) for source in self._access.projection.list_adapter_sources()]
        )

    def read_source(self, name: str) -> AdapterSourceItem:
        """Return one adapter source, with no token.

        Raises:
            ServiceAPIError: ``404 adapter-source-not-found``.
        """
        source = self._access.projection.read_adapter_source(name)
        if source is None:
            raise ServiceAPIError(404, "adapter-source-not-found", _SOURCE_NOT_FOUND_MESSAGE.format(name=name))
        return adapter_source_item(source)

    def create_source(
        self, principal: Principal, request: CreateAdapterSourceRequest, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Create an adapter source with its optional token (``POST /adapter-sources``).

        Raises:
            ServiceAPIError: ``503 credential-key-not-configured``, ``422 adapter-source-address-invalid``,
                ``422 adapter-source-token-invalid``, ``409 adapter-source-exists``, or a refusal of the key.
        """
        register_secret_values(value for value in (request.token,) if value)
        cipher = self._require_cipher()
        operation = CREATE_SOURCE_OPERATION
        name, address = request.name, request.address
        if address_refusal(address) is not None:
            raise self._source_refusal(
                principal, operation, name, 422, "adapter-source-address-invalid", _SOURCE_ADDRESS_INVALID_MESSAGE
            )
        if not _valid_value(request.token):
            raise self._source_refusal(
                principal, operation, name, 422, "adapter-source-token-invalid", _SOURCE_TOKEN_INVALID_MESSAGE
            )
        token = (
            None
            if request.token is None
            else encrypt_value(cipher, source_binding(name, address), _TOKEN_FIELD, request.token)
        )
        mutation = _Mutation(
            principal,
            idempotency_key,
            operation,
            _SOURCE_RESOURCE_KIND,
            name,
            {"name": name, "address": address, "token": request.token},
        )

        def act(now: datetime, answer: ReceiptAnswer[AdapterSource]) -> None:
            try:
                self._access.projection.create_adapter_source(
                    name=name,
                    address=address,
                    token=token,
                    actor=principal.actor,
                    now=now,
                    event_for=lambda created: self._source_event(
                        ADAPTER_SOURCE_CREATED, principal, operation, created, now
                    ),
                    answer=answer,
                    secrets=self._secrets,
                )
            except AdapterSourceExistsError:
                raise self._source_refusal(
                    principal, operation, name, 409, "adapter-source-exists", _SOURCE_EXISTS_MESSAGE.format(name=name)
                ) from None
            logger.info("adapter source created", adapter_source=name, address=address, token_set=token is not None)

        return self._mutate(cipher, mutation, 201, _source_body, act)

    def set_source_token(
        self, principal: Principal, name: str, request: AdapterSourceTokenRequest, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Replace the token of an adapter source, or remove it (``POST /adapter-sources/{name}/token``).

        The address does not change.

        Raises:
            ServiceAPIError: ``503 credential-key-not-configured``, ``422 adapter-source-token-invalid``,
                ``404 adapter-source-not-found``, or a refusal of the key.
        """
        register_secret_values(value for value in (request.token,) if value)
        cipher = self._require_cipher()
        operation = SET_SOURCE_TOKEN_OPERATION
        if not _valid_value(request.token):
            raise self._source_refusal(
                principal, operation, name, 422, "adapter-source-token-invalid", _SOURCE_TOKEN_INVALID_MESSAGE
            )
        mutation = _Mutation(
            principal, idempotency_key, operation, _SOURCE_RESOURCE_KIND, name, {"token": request.token}
        )

        def act(now: datetime, answer: ReceiptAnswer[AdapterSource]) -> None:
            projection = self._access.projection
            not_found = self._source_refusal_builder(principal, operation, name)
            current = projection.read_adapter_source(name)
            if current is None:
                raise not_found()
            token = (
                None
                if request.token is None
                else encrypt_value(cipher, source_binding(name, current.address), _TOKEN_FIELD, request.token)
            )
            try:
                source = projection.set_adapter_source_token(
                    name=name,
                    address=current.address,
                    token=token,
                    actor=principal.actor,
                    now=now,
                    event_for=lambda changed: self._source_event(
                        ADAPTER_SOURCE_TOKEN_CHANGED, principal, operation, changed, now
                    ),
                    answer=answer,
                    secrets=self._secrets,
                )
            except AdapterSourceNotFoundError:
                # Deleted, or deleted and created again with another address, since the read above.
                raise not_found() from None
            logger.info("adapter source token changed", adapter_source=name, token_set=source.token is not None)

        return self._mutate(cipher, mutation, 200, _source_body, act)

    def delete_source(self, principal: Principal, name: str, idempotency_key: str) -> tuple[int, dict[str, Any]]:
        """Delete an adapter source and its token (``DELETE /adapter-sources/{name}``); answer ``204``.

        The history entries and the version rows keep their copies of its name and its address. The
        deletion is not refused while a version was installed from it: the version runs from its
        stored source (decision of T270).

        Raises:
            ServiceAPIError: ``503 credential-key-not-configured``, ``404 adapter-source-not-found``,
                or a refusal of the key.
        """
        cipher = self._require_cipher()
        operation = DELETE_SOURCE_OPERATION
        mutation = _Mutation(principal, idempotency_key, operation, _SOURCE_RESOURCE_KIND, name, {})

        def act(now: datetime, answer: ReceiptAnswer[AdapterSource]) -> None:
            try:
                self._access.projection.delete_adapter_source(
                    name=name,
                    event_for=lambda deleted: self._source_event(
                        ADAPTER_SOURCE_DELETED, principal, operation, deleted, now
                    ),
                    answer=answer,
                    secrets=self._secrets,
                )
            except AdapterSourceNotFoundError:
                raise self._source_refusal(
                    principal,
                    operation,
                    name,
                    404,
                    "adapter-source-not-found",
                    _SOURCE_NOT_FOUND_MESSAGE.format(name=name),
                ) from None
            logger.info("adapter source deleted", adapter_source=name)

        return self._mutate(cipher, mutation, 204, _empty_body, act)

    def _source_refusal(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        principal: Principal,
        operation: str,
        name: str,
        status: int,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> ServiceAPIError:
        """Record the refusal of a change of an adapter source with its code, and return its answer."""
        self._record_refusal(principal, operation, outcome="rejected", cause=code, sources=(name,))
        return ServiceAPIError(status, code, message, details=details)

    def _source_refusal_builder(self, principal: Principal, operation: str, name: str) -> Callable[[], ServiceAPIError]:
        """Return the builder of the refusal ``404 adapter-source-not-found`` of a change, which records it."""

        def build() -> ServiceAPIError:
            return self._source_refusal(
                principal, operation, name, 404, "adapter-source-not-found", _SOURCE_NOT_FOUND_MESSAGE.format(name=name)
            )

        return build

    def _source_event(
        self, event_type: str, principal: Principal, operation: str, source: AdapterSource, now: datetime
    ) -> AuditEvent:
        return adapter_access_event(
            event_type, actor=principal.actor, operation=operation, sources=(source.name,), created_at=now
        )

    # ------------------------------------------------------------------
    # The steps of a change
    # ------------------------------------------------------------------

    def _require_cipher(self) -> CredentialCipher:
        if self._cipher is None:
            raise ServiceAPIError(503, "credential-key-not-configured", KEY_NOT_CONFIGURED_MESSAGE)
        return self._cipher

    def _record_refusal(  # pylint: disable=too-many-arguments
        self,
        principal: Principal,
        operation: str,
        *,
        outcome: str,
        cause: str,
        sources: Sequence[str] = (),
    ) -> None:
        event = adapter_access_event(
            ADAPTER_SOURCE_REFUSED,
            actor=principal.actor,
            operation=operation,
            sources=sources,
            outcome=outcome,
            cause=cause,
            created_at=self._access.now(),
        )
        self._access.projection.record_audit(event, secrets=self._secrets)

    def _mutate(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        cipher: CredentialCipher,
        mutation: _Mutation,
        status: int,
        body_for: Callable[[AdapterSource], Mapping[str, Any]],
        act: Callable[[datetime, ReceiptAnswer[AdapterSource]], None],
    ) -> tuple[int, dict[str, Any]]:
        """Run one change under its idempotency key and return its answer, or the stored answer of a repeat.

        ``act`` passes the answer to the store write, whose transaction stores it on the receipt
        (spec 037). ``body_for`` builds the body, which holds no value, from the written source; it
        runs inside that transaction and makes no store call. A refusal that ``act`` raises releases
        the receipt, so the same key can be sent again. A first attempt whose claim a newer attempt
        took answers ``409 idempotency-in-progress``.
        """
        projection = self._access.projection
        secrets = self._secrets
        now = self._access.now()
        fingerprint = cipher.request_fingerprint(
            canonical_json_bytes(
                {"operation": mutation.operation, "resource": mutation.resource_id, "body": mutation.content}
            )
        )
        receipt = MutationReceipt(
            receipt_id=f"m-{uuid4().hex}",
            actor=mutation.principal.actor,
            key_digest=sha256(mutation.idempotency_key.encode()).hexdigest(),
            operation=mutation.operation,
            request_fingerprint=fingerprint,
            reason=None,
            resource_kind=mutation.resource_kind,  # ty: ignore[invalid-argument-type]
            resource_id=mutation.resource_id,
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
        if stored.state == "accepted":
            # The first attempt stored its answer after the lookup above (FR-005).
            assert stored.response_status is not None
            assert stored.response_body is not None
            return stored.response_status, stored.response_body
        claimed_at = projection.claim_mutation(stored.receipt_id, secrets=secrets)
        if claimed_at is None:
            raise ServiceAPIError(409, "idempotency-in-progress", _IN_PROGRESS_MESSAGE, mutation_id=stored.receipt_id)
        answer = ReceiptAnswer(receipt_id=stored.receipt_id, claimed_at=claimed_at, status=status, body_for=body_for)
        # The receipt is released on every exit but an answer, a stop that is not an `Exception`
        # included, so a retry with the same key runs again instead of answering
        # `409 idempotency-in-progress` (issue 469). The release names the claim time: after the
        # transaction that stored the answer the receipt is `accepted`, and after a lost claim a newer
        # attempt holds it, so in both cases the release changes nothing.
        answered = False
        try:
            act(now, answer)
            answered = True
        except ReceiptClaimLostError:
            # A newer attempt holds the receipt: the release in `finally` leaves its claim in place.
            logger.warning(
                "adapter source claim lost",
                operation=mutation.operation,
                adapter_source=mutation.resource_id,
                mutation_id=stored.receipt_id,
            )
            raise ServiceAPIError(
                409, "idempotency-in-progress", _IN_PROGRESS_MESSAGE, mutation_id=stored.receipt_id
            ) from None
        finally:
            if not answered:
                projection.release_mutation(stored.receipt_id, claimed_at=claimed_at, secrets=secrets)
        completed = projection.lookup_mutation(stored.actor, stored.key_digest).value
        assert completed is not None
        assert completed.response_status is not None
        assert completed.response_body is not None
        return completed.response_status, completed.response_body


def _source_body(source: AdapterSource) -> dict[str, Any]:
    """Return the answer body of a created or changed adapter source, with no token; no store call."""
    return adapter_source_item(source).model_dump(mode="json")


def _empty_body(_source: AdapterSource) -> dict[str, Any]:
    """Return the answer body of a deletion: `204` has no body, so the receipt holds an empty one."""
    return {}


def _require_matching(stored: MutationReceipt, requested: MutationReceipt) -> None:
    if (stored.resource_kind, stored.operation, stored.request_fingerprint) != (
        requested.resource_kind,
        requested.operation,
        requested.request_fingerprint,
    ):
        raise ServiceAPIError(409, "idempotency-conflict", _IDEMPOTENCY_CONFLICT_MESSAGE, mutation_id=stored.receipt_id)
