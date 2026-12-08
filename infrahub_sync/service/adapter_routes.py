"""The routes of the adapters (spec 031, contracts/http-api.md).

``adapter_router`` builds them and ``app.py`` mounts them once:

- ``GET /adapters`` (one item for each adapter), ``GET /adapters/{name}``,
  ``GET /adapters/{name}/history`` and ``GET /adapters/{name}/versions/{version}``, for a caller that holds
  ``read-adapters`` (every account except ``worker``);
- ``POST /adapters/install/file``, for a caller that holds ``manage-adapters`` (Adapter Managers and
  administrators), with ``Idempotency-Key`` and the query parameters ``reason``, ``check`` and
  ``allow_reserved_name``. Its body is the bytes of an adapter file, ``application/zip``;
- ``POST /adapters/install/source``, for a holder of ``manage-adapters``, with the same headers and
  query parameters. Its body is the bytes of a source archive, ``application/zip``; the Sync API
  stores it with a build job and starts the flow run of the job, and never builds (FR-062);
- ``POST /adapters/install/adapter-source``, for a holder of ``manage-adapters``, with
  ``Idempotency-Key``. Its body names an adapter source, a tag or a commit, an optional directory,
  the reason and ``check``; the Sync API records a build job of the adapter source and starts it, and
  never reads the repository (FR-061);
- ``GET /adapter-builds/{build_job_id}``, for holders of ``read-adapters``: the state of one build job;
- ``POST /adapters/{name}/activate``, for a holder of ``manage-adapters``, with
  ``Idempotency-Key``: it makes a kept version active (FR-056);
- ``DELETE /adapters/{name}/versions/{version}``, for a holder of ``delete-adapter-versions``, with
  ``Idempotency-Key`` and the query parameter ``reason``: it removes a kept version that is not
  active (``adapter_removal``).

A route calls one method of ``adapter_actions.AdapterActions``. A mutation checks the permission in
a dependency, so a caller without it is refused before a byte of the body is read.

The install routes are asynchronous because they read the body as a stream: each stops at its limit
(of an adapter file, or of a source archive) and never holds more than that limit. FastAPI does not parse the body. The
checks, the object store and the product store block, so they run in the thread pool, which shares
the redaction registry of the request.
"""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import AfterValidator
from starlette.concurrency import run_in_threadpool

from infrahub_sync.client.models import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    MIN_LIMIT,
    REASON_MAX_LENGTH,
    AdapterActivateRequest,
    AdapterSourceInstallRequest,
)
from infrahub_sync.product_store.models import (
    ADAPTER_NAME_PATTERN,
    ADAPTER_VERSION_MAX_LENGTH,
    normalized_adapter_version,
)

from .account_actions import printable_reason
from .adapter_actions import (
    ACTIVATE_OPERATION,
    INSTALL_OPERATION,
    REMOVE_OPERATION,
    AdapterActionAnswer,
    AdapterActions,
    AdapterDetail,
    AdapterHistoryPage,
    AdapterPage,
    AdapterVersionDetail,
    AdapterVersionResource,
    BuildJobResource,
    SourceAccepted,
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


# The reason of an install and of a removal. A request with a body of bytes, and a DELETE request,
# carry it in the query, as the deletion of an account does.
_Reason = Annotated[str, Query(min_length=1, max_length=REASON_MAX_LENGTH), AfterValidator(printable_reason)]
_READ_ERRORS: dict[int | str, dict[str, Any]] = {status: {"model": ErrorEnvelope} for status in (401, 403, 404, 422)}
_INSTALL_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "model": AdapterActionAnswer,
        "description": (
            "The version is known with the same checksum, or the request is a check: no object was stored."
        ),
    },
    **{status: {"model": ErrorEnvelope} for status in (401, 403, 409, 413, 422, 503)},
}
_SOURCE_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {"model": AdapterActionAnswer, "description": "The request is a check: nothing was stored and nothing built."},
    **{status: {"model": ErrorEnvelope} for status in (401, 403, 409, 413, 422, 503)},
}
_ADAPTER_SOURCE_RESPONSES: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorEnvelope} for status in (401, 403, 404, 409, 422, 503)
}
# An identifier of a build job: the Sync API makes them, so a text outside this pattern names no job.
_BuildJobId = Annotated[str, Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")]
_MUTATION_ERRORS: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorEnvelope} for status in (401, 403, 404, 409, 422)
}
# The body is the file itself. Declared here because the route reads the stream and has no body parameter.
_INSTALL_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "description": "The bytes of the adapter file.",
        "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}},
    }
}
_SOURCE_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "description": "The bytes of the source archive of an adapter project.",
        "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}},
    }
}


def adapter_router(
    actions: AdapterActions,
    authenticate: Callable[..., Principal],
    idempotency_key: Callable[..., str],
) -> APIRouter:
    """Return the routes of the adapters: the reads, the install, the activation and the removal."""
    router = APIRouter()

    def manage(operation: str) -> Any:
        """Check the permission for this operation before reading a streamed file."""

        def require(principal: Annotated[Principal, Depends(authenticate)]) -> Principal:
            actions.require_permission(principal, operation)
            return principal

        return Depends(require)

    async def read_body(
        request: Request, principal: Principal, maximum: int, too_large: Callable[[Principal], ServiceAPIError]
    ) -> bytes:
        """Return the body of the request, and refuse it as soon as it passes ``maximum``.

        A ``Content-Length`` above the limit is refused before a byte is read. The stated length
        is not trusted for a body that is accepted: the bytes are counted as they arrive.

        Raises:
            ServiceAPIError: the refusal that ``too_large`` records and returns.
        """
        stated = request.headers.get("Content-Length", "")
        if stated.isascii() and stated.isdigit() and int(stated[:32]) > maximum:
            raise await run_in_threadpool(too_large, principal)
        received = bytearray()
        async for chunk in request.stream():
            received.extend(chunk)
            if len(received) > maximum:
                raise await run_in_threadpool(too_large, principal)
        return bytes(received)

    @router.get("/adapters", responses=_READ_ERRORS)
    def list_adapters(
        _principal: Annotated[Principal, Depends(authenticate)],
        name: Annotated[str | None, Query(pattern=ADAPTER_NAME_PATTERN)] = None,
        limit: Annotated[int, Query(ge=MIN_LIMIT, le=MAX_LIMIT)] = DEFAULT_LIMIT,
        cursor: Annotated[str | None, Query()] = None,
    ) -> AdapterPage:
        """Return one page of adapters, one item for each adapter, by name.

        Each item holds the active version with its origin and source, the kept versions, the
        newer version that a start added, and the number of configurations whose latest version
        names the adapter.
        """
        return actions.list_adapters(name=name, limit=limit, cursor=cursor)

    @router.post(
        "/adapters/install/file",
        status_code=201,
        response_model=AdapterActionAnswer,
        responses=_INSTALL_RESPONSES,
        openapi_extra=_INSTALL_BODY,
    )
    async def install_adapter_file(  # pylint: disable=too-many-positional-arguments  # FastAPI fills each parameter
        request: Request,
        principal: Annotated[Principal, manage(INSTALL_OPERATION)],
        key: Annotated[str, Depends(idempotency_key)],
        reason: _Reason,
        check: Annotated[bool, Query()] = False,
        allow_reserved_name: Annotated[bool, Query()] = False,
    ) -> JSONResponse:
        """Install a prebuilt adapter file and make its version active: the body is the bytes of the file.

        ``201`` when a new version became active, or when a removed version was stored again with
        the same checksum. ``200`` when the version is known with the same checksum, and for a
        check. The answer lists each configuration that is not valid with the new version: the
        version becomes active anyway. With ``check``, nothing is stored. The Sync API reads the
        declaration and the metadata of the file; it does not run the adapter.

        A file whose declaration names an adapter of the Sync image is refused with
        ``adapter-name-reserved`` unless ``allow_reserved_name`` is true. With it, the installer
        takes the origin of the file on trust: the history entry, the event and the answer record
        ``reserved_name_override``. ``infrahub`` and ``genericrestapi`` are refused with it too.
        """
        await run_in_threadpool(actions.require_prebuilt_installs, principal)
        data = await read_body(request, principal, actions.max_file_bytes, actions.body_too_large)
        status, content = await run_in_threadpool(
            actions.install_file,
            principal,
            data,
            reason=reason,
            check=check,
            idempotency_key=key,
            allow_reserved_name=allow_reserved_name,
        )
        return JSONResponse(status_code=status, content=content)

    @router.post(
        "/adapters/install/source",
        status_code=202,
        response_model=BuildJobResource,
        responses=_SOURCE_RESPONSES,
        openapi_extra=_SOURCE_BODY,
    )
    async def install_adapter_source(
        request: Request,
        principal: Annotated[Principal, manage(INSTALL_OPERATION)],
        key: Annotated[str, Depends(idempotency_key)],
        reason: _Reason,
        check: Annotated[bool, Query()] = False,
    ) -> JSONResponse:
        """Install an adapter from a source archive: the body is the bytes of the archive of an adapter project.

        The Sync API reads the archive as data and refuses it before it stores anything when it
        breaks a rule of a source archive. It never builds: it stores the archive and a build job
        in the state `waiting`, starts the job, and answers `202` with the job. A worker builds the
        adapter file and installs it; `GET /adapter-builds/{build_job_id}` shows the state and the
        result of the install. With `check`, the Sync API validates the configurations with the
        declaration only, answers `200` with `libraries_checked: false`, and stores nothing.
        When `INFRAHUB_SYNC_SOURCE_BUILDS` is `false`, the install and check are refused with
        `adapter-source-builds-disabled`.
        """
        data = await read_body(request, principal, actions.max_source_bytes, actions.source_too_large)
        accepted = await run_in_threadpool(
            actions.accept_source, principal, data, reason=reason, check=check, idempotency_key=key
        )
        if isinstance(accepted, SourceAccepted):
            status, content = await actions.start_build(accepted)
        else:
            status, content = accepted
        return JSONResponse(status_code=status, content=content)

    @router.post(
        "/adapters/install/adapter-source",
        status_code=202,
        response_model=BuildJobResource,
        responses=_ADAPTER_SOURCE_RESPONSES,
    )
    async def install_adapter_from_adapter_source(
        body: AdapterSourceInstallRequest,
        principal: Annotated[Principal, manage(INSTALL_OPERATION)],
        key: Annotated[str, Depends(idempotency_key)],
    ) -> JSONResponse:
        """Install an adapter from an adapter source, at a tag or a commit, below an optional directory.

        The request names the adapter source and never a token or an address. The Sync API records
        a build job in the state `waiting`, starts it, and answers `202` with the job; it reads no
        repository. A worker reads the repository at the address stored with the adapter source,
        builds the adapter file and installs it; `GET /adapter-builds/{build_job_id}` shows the state
        and the result of the install. A reserved name is installed only from the OpsMill repository
        at one of its tags; otherwise the job ends `failed` with `adapter-name-reserved`. With
        `check`, the job reads the declaration and validates the configurations, builds nothing, and
        its `install` holds the answer with `libraries_checked: false`; no version, no file and no
        history entry is stored. When `INFRAHUB_SYNC_SOURCE_BUILDS` is `false`, the install and
        check are refused with `adapter-source-builds-disabled`.
        """
        accepted = await run_in_threadpool(actions.accept_adapter_source, principal, body, idempotency_key=key)
        if isinstance(accepted, SourceAccepted):
            status, content = await actions.start_build(accepted)
        else:
            status, content = accepted
        return JSONResponse(status_code=status, content=content)

    @router.get("/adapter-builds/{build_job_id}", responses=_READ_ERRORS)
    def read_adapter_build(
        _principal: Annotated[Principal, Depends(authenticate)], build_job_id: _BuildJobId
    ) -> BuildJobResource:
        """Return the state of one build job and, once the install that followed the build ended, its result.

        `install` holds the answer of the install, or its refusal as an error envelope. A failed
        job names its cause and a fixed message.
        """
        return actions.read_build_job(build_job_id)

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
        """Return one page of the history of an adapter, newest first: each install and activation."""
        return actions.read_history(name, limit=limit, cursor=cursor)

    @router.get("/adapters/{name}/versions/{version}", responses=_READ_ERRORS)
    def read_adapter_version(
        _principal: Annotated[Principal, Depends(authenticate)], name: _Name, version: _Version
    ) -> AdapterVersionDetail:
        """Return one adapter version, also a removed one, with the declaration of its file."""
        return actions.read_version(name, _version(version))

    @router.post("/adapters/{name}/activate", response_model=AdapterActionAnswer, responses=_MUTATION_ERRORS)
    def activate_adapter(
        name: _Name,
        body: AdapterActivateRequest,
        principal: Annotated[Principal, manage(ACTIVATE_OPERATION)],
        key: Annotated[str, Depends(idempotency_key)],
    ) -> JSONResponse:
        """Make a kept version of the adapter active: an earlier one, a newer one, or one that a start added.

        The Sync API checks the stored version against this Sync release, validates the
        configurations whose source names the adapter, and answers the warning, as an install
        does. It reads no file and no address outside the deployment. With ``check``, nothing
        changes.
        """
        status, content = actions.activate(principal, name, body, key)
        return JSONResponse(status_code=status, content=content)

    @router.delete(
        "/adapters/{name}/versions/{version}", response_model=AdapterVersionResource, responses=_MUTATION_ERRORS
    )
    def remove_adapter_version(
        name: _Name,
        version: _Version,
        reason: _Reason,
        principal: Annotated[Principal, manage(REMOVE_OPERATION)],
        key: Annotated[str, Depends(idempotency_key)],
    ) -> JSONResponse:
        """Remove a kept adapter version that is not active, and answer it with the state `removed`.

        The active version is refused with `409 adapter-version-active`, and nothing changes: make
        another version active first. The record of the version and its history entries stay, so
        earlier runs, configuration versions and the history still show its name and version. The
        file is deleted: installing the same file again returns the version to `registered`.
        Removing a removed version answers `200` and changes nothing.
        """
        status, content = actions.remove(principal, name, _version(version), reason, key)
        return JSONResponse(status_code=status, content=content)

    return router
