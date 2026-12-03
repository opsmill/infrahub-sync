"""Private release authority held by one worker for the lifetime of a claim."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from hashlib import sha256
from secrets import token_urlsafe
from typing import TYPE_CHECKING, Final

from pydantic import SecretStr

if TYPE_CHECKING:
    from collections.abc import Iterator

CLAIM_PROOF_REFUSED: Final = "claim-proof-refused"
CLAIM_HEADER: Final = "X-Sync-Claim-Proof"


def new_claim_proof() -> SecretStr:
    """Generate an independent secret for a single execution or build."""
    return SecretStr(token_urlsafe(32))


_WORKER_PROOF: ContextVar[SecretStr | None] = ContextVar("worker_claim_proof", default=None)


@contextmanager
def worker_claim_scope() -> Iterator[SecretStr]:
    """Own a fresh proof for this worker invocation, including retries of its release request."""
    proof = new_claim_proof()
    token = _WORKER_PROOF.set(proof)
    try:
        yield proof
    finally:
        _WORKER_PROOF.reset(token)


def current_claim_proof() -> SecretStr | None:
    """Return the trusted worker invocation's proof, if a claim scope is bound."""
    return _WORKER_PROOF.get()


def verifier(proof: SecretStr) -> str:
    """Hash a high-entropy claim secret before it enters the product store."""
    return sha256(proof.get_secret_value().encode()).hexdigest()


@dataclass(frozen=True)
class ReleaseClaim:
    """Identify a run execution or build job and its private verifier."""

    resource_id: str
    worker_id: str
    digest: str | None = field(repr=False)
    flow_run_id: str | None = None
