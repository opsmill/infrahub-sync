"""The request and answer models of adapter sources (spec 031).

``contracts/http-api.md`` ("Adapter sources") states them. A request that can hold a token shows no
field in its representation or in a validation error. No answer model holds a token: the token of an
adapter source never leaves the Sync API (FR-069), so its release to a build job is removed (T247).
"""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 - Pydantic resolves the resource annotations at runtime.
from typing import Annotated, Final

from pydantic import BaseModel, ConfigDict, Field

from infrahub_sync.product_store.models import STORED_CREDENTIAL_NAME_PATTERN

# The longest address of an adapter source that the Sync API accepts.
ADDRESS_MAX_LENGTH: Final = 2048
# The longest token, as for the value of a stored credential.
ACCESS_VALUE_MAX_LENGTH: Final = 4096

# An adapter source has the name pattern of stored credentials (data-model.md, ``adapter_sources``).
AdapterSourceName = Annotated[str, Field(pattern=STORED_CREDENTIAL_NAME_PATTERN)]
Address = Annotated[str, Field(min_length=1, max_length=ADDRESS_MAX_LENGTH)]
AccessValue = Annotated[str, Field(min_length=1, max_length=ACCESS_VALUE_MAX_LENGTH)]


class _SecretRequest(BaseModel):
    """A request that can hold a value: no field is trimmed, echoed in an error or printed."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    def __repr__(self) -> str:
        """Show no field: a field can be a value."""
        return f"{type(self).__name__}()"

    __str__ = __repr__


class CreateAdapterSourceRequest(_SecretRequest):
    """A new adapter source: ``POST /adapter-sources``."""

    name: AdapterSourceName
    address: Address
    token: AccessValue | None = None


class AdapterSourceTokenRequest(_SecretRequest):
    """The new token of an adapter source, or ``None`` to remove it: ``POST /adapter-sources/{name}/token``."""

    token: AccessValue | None


class AdapterSourceItem(BaseModel):
    """An adapter source as the routes return it: its name, its address and whether a token is set; never the token.

    ``created_by`` and ``updated_by`` hold account identifiers here; the answer shows names.
    """

    name: str
    address: str
    token_set: bool
    created_by: str
    created_at: datetime
    updated_by: str | None
    updated_at: datetime | None


class AdapterSourceList(BaseModel):
    """Every adapter source, sorted by name."""

    items: list[AdapterSourceItem]
