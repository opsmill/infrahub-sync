"""The routes of the adapters (spec 031, contracts/http-api.md).

``adapter_router`` builds them and ``app.py`` mounts them once:

- ``GET /adapters`` (one item for each adapter), ``GET /adapters/{name}``,
  ``GET /adapters/{name}/history`` and ``GET /adapters/{name}/versions/{version}``, for a caller that holds
  ``read-adapters`` (every account except ``worker``);
- ``POST /adapters/install/adapter-source``, for a caller that holds ``manage-adapters`` (Adapter
  Managers and administrators), with
  ``Idempotency-Key``. Its body names an adapter source, a tag or a commit, the directory,
  an optional reason and ``check``; the Sync API reads the repository, checks the source and installs it in
  the request, with no build job (FR-061, FR-062);
- ``DELETE /adapters/{name}/versions/{version}``, for a holder of ``delete-adapter-versions``
  (administrators), with ``Idempotency-Key`` and the optional query parameter ``reason``: it removes a
  version that is not active, with its stored source (``adapter_removal``, decision of the product owner
  of 2026-12-08).

The expiry task also removes the stored source of a version that is not active and that no
unfinished run uses, in the transaction of an install (FR-096).

No route installs a prebuilt adapter file or an uploaded source archive (FR-060 and FR-063 removed):
an install names an adapter source.

A route calls one method of ``adapter_actions.AdapterActions``. A mutation checks the permission in
a dependency, so a caller without it is refused before the body is read. The install route runs
the fetch and the product store, which block, in the thread pool, which shares the redaction
registry of the request.
"""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import JSONResponse
from pydantic import AfterValidator
from starlette.concurrency import run_in_threadpool

from infrahub_sync.client.models import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    MIN_LIMIT,
    REASON_MAX_LENGTH,
    AdapterSourceInstallRequest,
)
from infrahub_sync.product_store.models import (
    ADAPTER_NAME_PATTERN,
    ADAPTER_VERSION_MAX_LENGTH,
    normalized_adapter_version,
)

from .account_actions import printable_reason
from .adapter_actions import (
    INSTALL_OPERATION,
    REMOVE_OPERATION,
    AdapterActionAnswer,
    AdapterActions,
    AdapterDetail,
    AdapterHistoryPage,
    AdapterPage,
    AdapterVersionDetail,
    AdapterVersionResource,
)
from .auth import Principal
from .models import ErrorEnvelope
from .service import ServiceAPIError

# A name outside the pattern is refused as an invalid request, before it reaches a record or a message.
_Name = Annotated[str, Path(pattern=ADAPTER_NAME_PATTERN)]
# The version is not checked against a pattern: a text that is not a version names no adapter version.
# Each route passes it through `_version` first, so the raw text never reaches a record or a log line.
_Version = Annotated[str, Path(min_length=1, max_length=ADAPTER_VERSION_MAX_LENGTH)]
_NOT_FOUND_MESSAGE = "no adapter version has this name and this version"


def _version(text: str) -> str:
    """Return the normal form of the version in a path, as the store holds it.

    A text that is not a version, such as one with a control character, names no adapter version:
    it is answered ``404 adapter-version-not-found`` before any receipt, audit event or log line,
    so the raw text is never recorded.

    Raises:
        ServiceAPIError: ``404 adapter-version-not-found``.
    """
    try:
        return normalized_adapter_version(text)
    except ValueError:
        raise ServiceAPIError(404, "adapter-version-not-found", _NOT_FOUND_MESSAGE) from None


# The optional reason of a removal. A DELETE request carries it in the query, as the deletion of an account does.
_Reason = Annotated[str | None, Query(min_length=1, max_length=REASON_MAX_LENGTH), AfterValidator(printable_reason)]
_READ_ERRORS: dict[int | str, dict[str, Any]] = {status: {"model": ErrorEnvelope} for status in (401, 403, 404, 422)}
_ADAPTER_SOURCE_RESPONSES: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorEnvelope} for status in (401, 403, 404, 409, 422, 500, 502, 503)
}
_MUTATION_ERRORS: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorEnvelope} for status in (401, 403, 404, 409, 422)
}


def adapter_router(
    actions: AdapterActions,
    authenticate: Callable[..., Principal],
    idempotency_key: Callable[..., str],
) -> APIRouter:
    """Return the routes of the adapters: the reads, the install and the removal."""
    router = APIRouter()

    def manage(operation: str) -> Any:
        """Check the permission for this operation before reading a streamed file."""

        def require(principal: Annotated[Principal, Depends(authenticate)]) -> Principal:
            actions.require_permission(principal, operation)
            return principal

        return Depends(require)

    @router.get("/adapters", responses=_READ_ERRORS)
    def list_adapters(
        _principal: Annotated[Principal, Depends(authenticate)],
        name: Annotated[str | None, Query(pattern=ADAPTER_NAME_PATTERN)] = None,
        limit: Annotated[int, Query(ge=MIN_LIMIT, le=MAX_LIMIT)] = DEFAULT_LIMIT,
        cursor: Annotated[str | None, Query()] = None,
    ) -> AdapterPage:
        """Return one page of adapters, one item for each adapter, by name.

        Each item holds the active version with its origin and source, the kept versions, and the
        number of configurations whose latest version names the adapter.
        """
        return actions.list_adapters(name=name, limit=limit, cursor=cursor)

    @router.post(
        "/adapters/install/adapter-source",
        status_code=201,
        response_model=AdapterActionAnswer,
        responses=_ADAPTER_SOURCE_RESPONSES,
    )
    async def install_adapter_from_adapter_source(
        body: AdapterSourceInstallRequest,
        principal: Annotated[Principal, manage(INSTALL_OPERATION)],
        key: Annotated[str, Depends(idempotency_key)],
    ) -> JSONResponse:
        """Install an adapter from an adapter source, at a tag or a commit, below the directory of the project.

        The request names the adapter source and never a token or an address. During the request
        the Sync API reads the repository at the address stored with the adapter source, with its
        token, checks the source as data, reads the metadata of each locked wheel from its package
        index, and stores the source, the version and the history entry. It answers `201` when the
        active version changed and `200` otherwise, with the answer of an install. No build job is
        created. An adapter named `infrahub` is part of Sync and is refused with
        `adapter-name-reserved`. With `check`, the Sync API fetches the source and runs every check,
        and stores nothing. A repository or a package index that does not answer gives `502`.
        """
        # The thread pool shares the redaction registry of the request; the fetch does not hold the event loop.
        status, content = await run_in_threadpool(actions.install_adapter_source, principal, body, idempotency_key=key)
        return JSONResponse(status_code=status, content=content)

    @router.get("/adapters/{name}", responses=_READ_ERRORS)
    def read_adapter(_principal: Annotated[Principal, Depends(authenticate)], name: _Name) -> AdapterDetail:
        """Return one adapter, with each version, kept and removed, and the configurations that are not valid."""
        return actions.read_adapter(name)

    @router.get("/adapters/{name}/history", responses=_READ_ERRORS)
    def read_adapter_history(
        _principal: Annotated[Principal, Depends(authenticate)],
        name: _Name,
        limit: Annotated[int, Query(ge=MIN_LIMIT, le=MAX_LIMIT)] = DEFAULT_LIMIT,
        cursor: Annotated[str | None, Query()] = None,
    ) -> AdapterHistoryPage:
        """Return one page of the history of an adapter, newest first: each install."""
        return actions.read_history(name, limit=limit, cursor=cursor)

    @router.get("/adapters/{name}/versions/{version}", responses=_READ_ERRORS)
    def read_adapter_version(
        _principal: Annotated[Principal, Depends(authenticate)], name: _Name, version: _Version
    ) -> AdapterVersionDetail:
        """Return one adapter version, also a removed one, with the declaration of its file."""
        return actions.read_version(name, _version(version))

    @router.delete(
        "/adapters/{name}/versions/{version}", response_model=AdapterVersionResource, responses=_MUTATION_ERRORS
    )
    def remove_adapter_version(
        name: _Name,
        version: _Version,
        principal: Annotated[Principal, manage(REMOVE_OPERATION)],
        key: Annotated[str, Depends(idempotency_key)],
        reason: _Reason = None,
    ) -> JSONResponse:
        """Remove an adapter version that is not active, with its stored source, and answer it with the state `removed`.

        The active version is refused with `409 adapter-version-active`, and nothing changes: install
        another version first. A saved plan or an interrupted write of the version does not refuse
        the removal: a later verify, apply or resume of it is refused with `409
        adapter-version-removed`, and a new plan is needed. The record of the version, its history
        entries and the run records stay. Installing the same source again stores it again and
        returns the version to `registered`. Removing a removed version answers `200` and changes
        nothing.
        """
        status, content = actions.remove(principal, name, _version(version), reason, key)
        return JSONResponse(status_code=status, content=content)

    return router
