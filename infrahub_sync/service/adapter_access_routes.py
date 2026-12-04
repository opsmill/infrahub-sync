"""The routes of adapter sources (spec 031, contracts/http-api.md).

``adapter_access_router`` builds them and ``app.py`` mounts them once. Every route needs
``manage-adapter-sources`` (administrators), the reads included, and every change takes ``Idempotency-Key``:

- ``GET /adapter-sources``, ``GET /adapter-sources/{name}``, ``POST /adapter-sources``,
  ``POST /adapter-sources/{name}/token`` and ``DELETE /adapter-sources/{name}``: the adapter sources.

A route calls one method of ``adapter_access_actions.AdapterAccessActions``. The permission is
checked in a dependency declared before the key and the body, so the refusal comes before the body
is checked against its schema. No answer holds a token or a password.

The routes are synchronous: a store call and an encryption block, so each request runs in the
thread pool, which shares the redaction registry of the request.
"""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Response
from fastapi.responses import JSONResponse

from infrahub_sync.product_store.models import STORED_CREDENTIAL_NAME_PATTERN

from .adapter_access_actions import (
    CREATE_SOURCE_OPERATION,
    DELETE_SOURCE_OPERATION,
    READ_SOURCES_OPERATION,
    SET_SOURCE_TOKEN_OPERATION,
    AdapterAccessActions,
)
from .adapter_access_models import (
    AdapterSourceItem,
    AdapterSourceList,
    AdapterSourceTokenRequest,
    CreateAdapterSourceRequest,
)
from .auth import Principal
from .models import ErrorEnvelope

_READ_ERRORS: dict[int | str, dict[str, Any]] = {status: {"model": ErrorEnvelope} for status in (401, 403, 404, 422)}
_CHANGE_ERRORS: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorEnvelope} for status in (401, 403, 404, 409, 422, 503)
}
# A name outside the pattern is refused as an invalid request, before it reaches a record or a message.
_SourceName = Annotated[str, Path(pattern=STORED_CREDENTIAL_NAME_PATTERN)]


def adapter_access_router(
    actions: AdapterAccessActions,
    authenticate: Callable[..., Principal],
    idempotency_key: Callable[..., str],
) -> APIRouter:
    """Return the routes of adapter sources."""
    router = APIRouter()

    def manage(operation: str) -> Any:
        """Return the dependency that lets a holder of ``manage-adapter-sources`` through, and records a refusal."""

        def require(principal: Annotated[Principal, Depends(authenticate)]) -> Principal:
            actions.require_permission(principal, operation)
            return principal

        return Depends(require)

    @router.get("/adapter-sources", responses=_READ_ERRORS)
    def list_sources(_principal: Annotated[Principal, manage(READ_SOURCES_OPERATION)]) -> AdapterSourceList:
        """Return every adapter source by name: its address and whether a token is set, never the token."""
        return actions.list_sources()

    @router.get("/adapter-sources/{name}", responses=_READ_ERRORS)
    def read_source(
        _principal: Annotated[Principal, manage(READ_SOURCES_OPERATION)], name: _SourceName
    ) -> AdapterSourceItem:
        """Return one adapter source: its address and whether a token is set, never the token."""
        return actions.read_source(name)

    @router.post("/adapter-sources", status_code=201, response_model=AdapterSourceItem, responses=_CHANGE_ERRORS)
    def create_source(
        principal: Annotated[Principal, manage(CREATE_SOURCE_OPERATION)],
        key: Annotated[str, Depends(idempotency_key)],
        body: CreateAdapterSourceRequest,
    ) -> JSONResponse:
        """Create an adapter source: a name, an https:// address and an optional access token.

        The token is encrypted with the key of stored credentials and released only to the worker of
        a build job of this adapter source, for this address. The address never changes: to change
        it, delete the adapter source and create another.
        """
        status, content = actions.create_source(principal, body, key)
        return JSONResponse(status_code=status, content=content)

    @router.post("/adapter-sources/{name}/token", response_model=AdapterSourceItem, responses=_CHANGE_ERRORS)
    def set_source_token(
        principal: Annotated[Principal, manage(SET_SOURCE_TOKEN_OPERATION)],
        key: Annotated[str, Depends(idempotency_key)],
        name: _SourceName,
        body: AdapterSourceTokenRequest,
    ) -> JSONResponse:
        """Replace the token of an adapter source, or remove it with `{"token": null}`. The address does not change."""
        status, content = actions.set_source_token(principal, name, body, key)
        return JSONResponse(status_code=status, content=content)

    @router.delete("/adapter-sources/{name}", status_code=204, response_class=Response, responses=_CHANGE_ERRORS)
    def delete_source(
        principal: Annotated[Principal, manage(DELETE_SOURCE_OPERATION)],
        key: Annotated[str, Depends(idempotency_key)],
        name: _SourceName,
    ) -> Response:
        """Delete an adapter source and its token.

        Refused with `409 adapter-source-in-use` while a build job of the adapter source is `waiting`
        or `building`. The build jobs and the history keep its name and its address.
        """
        status, _content = actions.delete_source(principal, name, key)
        return Response(status_code=status)

    return router
