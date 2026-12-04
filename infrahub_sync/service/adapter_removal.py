"""The removal of an adapter version (spec 031, contracts/http-api.md, research R7 and R13).

``DELETE /adapters/{name}/versions/{version}`` calls :meth:`AdapterRemovals.remove`. An
administrator names a kept adapter version that is not active, and gives a reason. The version goes
to the state ``removed`` and the object of its adapter file is deleted. The row and the history
entries stay, so an earlier run, an earlier configuration version and the history still show the
name and the version (FR-044).

The order of the checks, each of which refuses the request and changes nothing:

1. the permission ``delete-adapter-versions``, in a route dependency (``403 forbidden``);
2. the reason, which must hold no secret of the process (``422 secret-parameter-refused``);
3. the adapter version: it exists (``404 adapter-version-not-found``) and it is not the active
   version of its adapter (``409 adapter-version-active``, FR-043). The store runs both in the
   transaction that changes the row, after it locks the row of the active version, so a removal
   and an activation of the same version never both succeed (FR-042).

A version that is removed already answers ``200`` with its resource: nothing is written and no
event is recorded.

The object: the row changes first, and the object is deleted after that transaction. When the object
store cannot delete the object, the answer is still ``200`` with the state ``removed``, and one log
line names the adapter version. The object is left in the object store. No run reads the object of
a removed version, and an install of the same file finds the object present.

Idempotency: the request takes ``Idempotency-Key``. Its receipt stores the answer, so a repeat with
the same key returns that answer. A refusal releases the receipt, so the same key can be sent again.

Audit: an accepted removal writes ``adapter.removed`` with the row, in the transaction of the row.
Each refusal writes ``adapter.removal_refused`` with its code. No event, answer or log line holds a
value of a setting or a byte of the adapter file.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import TYPE_CHECKING, Any, Final
from uuid import uuid4

import structlog

from infrahub_sync.plan.canonical import canonical_json_bytes
from infrahub_sync.product_store import MutationReceipt
from infrahub_sync.product_store.adapter_installs import AdapterVersionActiveError
from infrahub_sync.product_store.adapter_versions import AdapterVersionNotFoundError

from .events import ADAPTER_REMOVAL_REFUSED, ADAPTER_REMOVED, adapter_event
from .service import REASON_REFUSED_MESSAGE, ServiceAPIError, is_free_text

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from datetime import datetime

    from infrahub_sync.product_store import AdapterVersion, AuditEvent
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
    "the version {version!r} is the active version of the adapter {name!r}; make another version active with "
    "`infrahub-sync adapters activate` or install a new version, then remove this version"
)


@dataclass(frozen=True)
class _Request:
    """One removal request: who sent it, what it names, and why."""

    principal: Principal
    name: str
    version: str
    reason: str


class AdapterRemovals:
    """The removal action of the adapter routes, over the product store of the service.

    ``resource`` builds the answer of the routes for one adapter version, as the read route does.
    """

    def __init__(
        self,
        access: AccountAccess,
        *,
        resource: Callable[[AdapterVersion], AdapterVersionResource],
        secrets: Sequence[str] = (),
    ) -> None:
        self._access = access
        self._resource = resource
        self._secrets = tuple(secrets)

    def remove(
        self, principal: Principal, name: str, version: str, reason: str, idempotency_key: str
    ) -> tuple[int, dict[str, Any]]:
        """Remove the adapter version, and answer ``200`` with its resource in the state ``removed``.

        A version that is removed already gives the same answer, and nothing changes.

        Raises:
            ServiceAPIError: ``422 secret-parameter-refused``, ``404 adapter-version-not-found``,
                ``409 adapter-version-active``, or a refusal of the key. Nothing changed, and the
                refusal is recorded.
        """
        request = _Request(principal=principal, name=name, version=version, reason=reason)
        if not is_free_text(reason, self._secrets):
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
        if stored.state == "accepted" or not projection.claim_mutation(stored.receipt_id, secrets=self._secrets):
            raise ServiceAPIError(409, "idempotency-in-progress", _IN_PROGRESS_MESSAGE, mutation_id=stored.receipt_id)
        try:
            change = projection.remove_adapter_version(
                name,
                version,
                actor=principal.actor,
                now=now,
                event_for=_removed_event(request, now),
                secrets=self._secrets,
            )
        except AdapterVersionNotFoundError:
            projection.release_mutation(stored.receipt_id, secrets=self._secrets)
            raise self._refusal(request, 404, "adapter-version-not-found", _NOT_FOUND_MESSAGE) from None
        except AdapterVersionActiveError as error:
            projection.release_mutation(stored.receipt_id, secrets=self._secrets)
            message = _ACTIVE_MESSAGE.format(version=error.version.adapter_version, name=error.version.adapter_name)
            raise self._refusal(request, 409, "adapter-version-active", message) from None
        except Exception:
            projection.release_mutation(stored.receipt_id, secrets=self._secrets)
            raise
        completed = projection.complete_mutation(
            stored.receipt_id,
            response_status=_REMOVED_STATUS,
            response_body=self._resource(change.version).model_dump(mode="json"),
            flow_run_id=None,
            secrets=self._secrets,
        )
        logger.info(
            "adapter version removal answered",
            adapter=change.version.adapter_name,
            version=change.version.adapter_version,
            sha256=change.version.sha256,
            outcome=change.outcome,
            file_deleted=change.file_deleted,
        )
        assert completed.response_status is not None
        assert completed.response_body is not None
        return completed.response_status, completed.response_body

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
