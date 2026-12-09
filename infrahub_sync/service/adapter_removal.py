"""The removal of an adapter version by an administrator (spec 031, contracts/http-api.md).

``DELETE /adapters/{name}/versions/{version}`` calls :meth:`AdapterRemovals.remove`. An
administrator names an adapter version that is not active, and can give a reason. In one transaction,
the stored source of the version is removed and the version goes to the state ``removed`` with the
account, as the expiry task does for ``sync:expiry`` (decision of the product owner of 2026-12-08).
The row, the history entries and the run records stay, so an earlier run, an earlier configuration
version and the history still show the name and the version (FR-044).

An unfinished run does not keep the version from this removal. A later verify, apply or resume of a
saved plan of that version is refused with ``409 adapter-version-removed``, and the message says to
make a new plan. A stage that is running keeps the directory that it loaded and finishes: a worker
removes the directory of an inactive version once no stage leases it (FR-030c). The expiry task
still keeps the stored sources that unfinished runs use (FR-096).

The order of the checks, each of which refuses the request and changes nothing:

1. the permission ``delete-adapter-versions``, in a route dependency (``403 forbidden``);
2. the reason, when one is given, which must hold no secret of the process
   (``422 secret-parameter-refused``);
3. the adapter version: it exists (``404 adapter-version-not-found``) and it is not the active
   version of its adapter (``409 adapter-version-active``). The store runs both in the
   transaction that changes the row, after it locks the row of the active version, so a removal
   never removes the version that an install made active.

A version that is removed already, by an account or by the expiry task, answers ``200`` with its
resource: nothing is written and no event is recorded.

Idempotency: the request takes ``Idempotency-Key``. The transaction that removes the version also
stores the answer on the receipt (spec 037), so a repeat with the same key returns that answer, also
after the process stopped before it answered. A refusal releases the receipt, so the same key can be
sent again. A process that stops before the commit leaves the receipt claimed: once the claim is
older than the reclaim age, a repeat claims it again and removes the version. A first attempt that
reaches its transaction after such a reclaim writes nothing and answers ``409 idempotency-in-progress``.

Audit: an accepted removal writes ``adapter.removed`` with the account and the reason, or no reason, in the
transaction of the row. A refusal of the permission, of the reason or of the adapter version writes
``adapter.removal_refused`` with its code. A refusal of the key (``409 idempotency-conflict``,
``409 idempotency-in-progress``) writes no event. No event,
answer or log line holds a value of a setting or a byte of the stored source.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import TYPE_CHECKING, Any, Final
from uuid import uuid4

import structlog

from infrahub_sync.plan.canonical import canonical_json_bytes
from infrahub_sync.product_store import MutationReceipt, ReceiptAnswer, ReceiptClaimLostError
from infrahub_sync.product_store.adapter_installs import AdapterVersionActiveError
from infrahub_sync.product_store.adapter_versions import AdapterVersionNotFoundError
from infrahub_sync.product_store.worker_readiness import ready_counts

from .events import ADAPTER_REMOVAL_REFUSED, ADAPTER_REMOVED, adapter_event
from .service import REASON_REFUSED_MESSAGE, ServiceAPIError, is_free_text

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from datetime import datetime

    from infrahub_sync.product_store import AdapterVersion, AuditEvent
    from infrahub_sync.product_store.adapter_installs import AdapterRemoval
    from infrahub_sync.product_store.adapter_versions import AdapterVersionChange

    from .adapter_models import AdapterVersionResource
    from .auth import Principal
    from .service import AccountAccess

logger = structlog.get_logger(__name__)

REMOVE_OPERATION: Final = "adapter-remove"
_RESOURCE_KIND: Final = "adapter_version"
_REMOVED_STATUS: Final = 200
_IDEMPOTENCY_CONFLICT_MESSAGE = "Idempotency-Key was already used by this actor for different content"
_IN_PROGRESS_MESSAGE = "the matching request is still being processed"
_NOT_FOUND_MESSAGE = "no adapter version has this name and this version"
_ACTIVE_MESSAGE = (
    "the version {version!r} is the active version of the adapter {name!r}; install another version, or an "
    "earlier version again, with `infrahub-sync adapters install`, then remove this version"
)


@dataclass(frozen=True)
class _Request:
    """One removal request: who sent it, what it names, and why."""

    principal: Principal
    name: str
    version: str
    reason: str | None


class AdapterRemovals:
    """The removal action of the adapter routes, over the product store of the service.

    ``resource`` builds the answer of the routes for one adapter version, as the read route does, from
    the version, the active version of its adapter and the number of sync workers that have each
    version ready. It makes no store call: it runs inside the transaction of the removal, which reads
    what it needs.
    """

    def __init__(
        self,
        access: AccountAccess,
        *,
        resource: Callable[[AdapterVersion, str | None, Mapping[tuple[str, str, str], int]], AdapterVersionResource],
        secrets: Sequence[str] = (),
    ) -> None:
        self._access = access
        self._resource = resource
        self._secrets = tuple(secrets)

    def remove(
        self, principal: Principal, name: str, version: str, reason: str | None, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Remove the adapter version, and answer ``200`` with its resource in the state ``removed``.

        A version that is removed already gives the same answer, and nothing changes.

        Raises:
            ServiceAPIError: ``422 secret-parameter-refused``, ``404 adapter-version-not-found``,
                ``409 adapter-version-active``, which are recorded, or a refusal of the key, which is
                not recorded. Nothing changed.
        """
        request = _Request(principal=principal, name=name, version=version, reason=reason)
        if reason is not None and not is_free_text(reason, self._secrets):
            self._record_refusal(request, "secret-parameter-refused", outcome="refused-secret-parameter")
            raise ServiceAPIError(422, "secret-parameter-refused", REASON_REFUSED_MESSAGE)
        projection = self._access.projection
        now = self._access.now()
        receipt = MutationReceipt(
            receipt_id=f"m-{uuid4().hex}",
            actor=principal.actor,
            key_digest=sha256(idempotency_key.encode()).hexdigest(),
            operation=REMOVE_OPERATION,
            request_fingerprint=_fingerprint(request),
            reason=reason,
            resource_kind=_RESOURCE_KIND,
            resource_id=f"{name}@{version}",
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
        stored, _created = projection.reserve_mutation(receipt, secrets=self._secrets)
        _require_matching(stored, receipt)
        if stored.state == "accepted":
            # The first attempt stored its answer after the lookup above (FR-005).
            assert stored.response_status is not None
            assert stored.response_body is not None
            return stored.response_status, stored.response_body
        claimed_at = projection.claim_mutation(stored.receipt_id, secrets=self._secrets)
        if claimed_at is None:
            raise ServiceAPIError(409, "idempotency-in-progress", _IN_PROGRESS_MESSAGE, mutation_id=stored.receipt_id)
        answer = ReceiptAnswer(
            receipt_id=stored.receipt_id,
            claimed_at=claimed_at,
            status=_REMOVED_STATUS,
            body_for=self._answer_body,
        )
        # The receipt is released on every exit but an answer, a stop that is not an `Exception`
        # included, so a retry with the same key runs again instead of answering
        # `409 idempotency-in-progress` (issue 469). The release names the claim time: after the
        # transaction that stored the answer the receipt is `accepted`, and after a lost claim a newer
        # attempt holds it, so in both cases the release changes nothing.
        removed = False
        try:
            change = projection.remove_adapter_version(
                name,
                version,
                actor=principal.actor,
                now=now,
                event_for=_removed_event(request, now),
                answer=answer,
                secrets=self._secrets,
            )
            removed = True
        except ReceiptClaimLostError:
            # A newer attempt holds the receipt: the release in `finally` leaves its claim in place.
            logger.warning("adapter removal claim lost", adapter=name, version=version, mutation_id=stored.receipt_id)
            raise ServiceAPIError(
                409, "idempotency-in-progress", _IN_PROGRESS_MESSAGE, mutation_id=stored.receipt_id
            ) from None
        except AdapterVersionNotFoundError:
            raise self._refusal(request, 404, "adapter-version-not-found", _NOT_FOUND_MESSAGE) from None
        except AdapterVersionActiveError as error:
            message = _ACTIVE_MESSAGE.format(version=error.version.adapter_version, name=error.version.adapter_name)
            raise self._refusal(request, 409, "adapter-version-active", message) from None
        finally:
            if not removed:
                projection.release_mutation(stored.receipt_id, claimed_at=claimed_at, secrets=self._secrets)
        completed = projection.lookup_mutation(stored.actor, stored.key_digest).value
        logger.info(
            "adapter version removal answered",
            adapter=change.version.adapter_name,
            version=change.version.adapter_version,
            sha256=change.version.sha256,
            outcome=change.outcome,
        )
        assert completed is not None
        assert completed.response_status is not None
        assert completed.response_body is not None
        return completed.response_status, completed.response_body

    def _answer_body(self, written: AdapterRemoval) -> dict[str, Any]:
        """Build the answer body from what the transaction of the removal wrote and read; no store call."""
        resource = self._resource(written.change.version, written.active_version, ready_counts(written.readiness))
        return resource.model_dump(mode="json")

    def _refusal(
        self, request: _Request, status: int, code: str, message: str, *, details: dict[str, Any] | None = None
    ) -> ServiceAPIError:
        """Record the refusal of a removal with its code, and return the answer of the refusal."""
        self._record_refusal(request, code, outcome="rejected", reason=request.reason)
        logger.info("adapter removal refused", code=code, adapter=request.name, version=request.version)
        return ServiceAPIError(status, code, message, details=details)

    def _record_refusal(self, request: _Request, cause: str, *, outcome: str, reason: str | None = None) -> None:
        event = adapter_event(
            ADAPTER_REMOVAL_REFUSED,
            actor=request.principal.actor,
            operation=REMOVE_OPERATION,
            name=request.name,
            version=request.version,
            reason=reason,
            outcome=outcome,
            cause=cause,
            created_at=self._access.now(),
        )
        self._access.projection.record_audit(event, secrets=self._secrets)


def _removed_event(request: _Request, now: datetime) -> Callable[[AdapterVersionChange], AuditEvent]:
    """Return the builder of the event of a removal, which the store writes with the row."""

    def build(change: AdapterVersionChange) -> AuditEvent:
        version = change.version
        return adapter_event(
            ADAPTER_REMOVED,
            actor=request.principal.actor,
            operation=REMOVE_OPERATION,
            name=version.adapter_name,
            version=version.adapter_version,
            sha256=version.sha256,
            reason=request.reason,
            created_at=now,
        )

    return build


def _fingerprint(request: _Request) -> str:
    """Return the digest of what a removal request asks for, which a repeat with the same key must match."""
    return sha256(
        canonical_json_bytes(
            {
                "operation": REMOVE_OPERATION,
                "name": request.name,
                "version": request.version,
                "reason": request.reason,
            }
        )
    ).hexdigest()


def _require_matching(stored: MutationReceipt, receipt: MutationReceipt) -> None:
    if (stored.resource_kind, stored.resource_id, stored.operation, stored.request_fingerprint) != (
        receipt.resource_kind,
        receipt.resource_id,
        receipt.operation,
        receipt.request_fingerprint,
    ):
        raise ServiceAPIError(409, "idempotency-conflict", _IDEMPOTENCY_CONFLICT_MESSAGE, mutation_id=stored.receipt_id)
