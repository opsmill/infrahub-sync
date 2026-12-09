"""Encrypted adapter-source tokens as stored in the product database."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class EncryptedValue:
    """The key identifier, nonce and ciphertext of one encrypted access token."""

    key_id: str
    nonce: bytes = field(repr=False)
    ciphertext: bytes = field(repr=False)


def encrypted_columns(value: EncryptedValue | None) -> tuple[str | None, str | None, str | None]:
    """Return the three database columns of an encrypted value."""
    if value is None:
        return None, None, None
    return (
        value.key_id,
        base64.b64encode(value.nonce).decode("ascii"),
        base64.b64encode(value.ciphertext).decode("ascii"),
    )


def encrypted_from_columns(key_id: Any, nonce: Any, ciphertext: Any) -> EncryptedValue | None:
    """Rebuild an encrypted value from its three database columns."""
    if key_id is None or nonce is None or ciphertext is None:
        return None
    return EncryptedValue(
        key_id=str(key_id), nonce=base64.b64decode(str(nonce)), ciphertext=base64.b64decode(str(ciphertext))
    )
