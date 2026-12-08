"""The routes of stored credentials for accounts (spec 027, contracts/http-api.md).

``credential_router`` builds them and ``app.py`` mounts them once:

- ``GET /credentials`` and ``GET /credentials/{name}``, with the read-credentials permission;
- ``POST /credentials``, ``PUT /credentials/{name}/value``, ``PATCH /credentials/{name}`` and
  ``DELETE /credentials/{name}``, for a caller that holds ``manage-credentials`` (Credential Managers and
  administrators), each with ``Idempotency-Key``. The deletion answers ``409 credential-in-use`` while the
  latest version of a configuration, or a schedule that is not deleted, names the credential
  (FR-010). No route changes the name of a credential (FR-011);
- ``POST /worker/runs/{run_id}/credentials``, for the ``worker`` account only (FR-005). It is the
  one route whose answer holds values. It takes no ``Idempotency-Key`` and writes no mutation
  receipt, because a receipt stores the answer;
- ``POST /worker/adapter-builds/{build_job_id}/credentials``, for the ``worker`` account only (spec
  031, FR-069): the access values of one build job, each with the address stored with it, only
  while the job is ``building``, before its deadline, and only with the proof of its claimant.
  Like the route of a run, it
  takes no ``Idempotency-Key`` and writes no receipt, because a receipt stores the answer;
- ``POST /worker/schedules/{schedule_id}/proposed-change-states``, for the ``worker`` account only.
  The Sync API reads the states of the schedule's earlier proposed changes from Infrahub itself,
  with the stored credential of the destination, and answers with the states only. The request
  has no body: the address and the identifiers come from the stored rows. It takes no
  ``Idempotency-Key`` and writes no receipt and no event.

A route calls one method of ``credential_actions.CredentialActions``. A changing route checks the
permission in a dependency declared before the key and the body, so the refusal comes before the
request body is checked against its schema, as on the account routes. No answer of a route for
accounts holds a value.

The routes are synchronous: a store call and an encryption block, so each request runs in the
thread pool, which shares the redaction registry of the request.
"""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Path, Query, Response
from fastapi.responses import JSONResponse
from pydantic import SecretStr

from infrahub_sync.client.models import CREDENTIAL_NAME_PATTERN, DEFAULT_LIMIT, MAX_LIMIT, MIN_LIMIT
from infrahub_sync.product_store.claim_proof import CLAIM_HEADER

from .adapter_access_models import ReleaseBuildAccessRequest, ReleasedBuildAccess
from .auth import Principal
from .credential_actions import (
    CREATE_OPERATION,
    DELETE_OPERATION,
    DESCRIBE_OPERATION,
    MANAGE_CREDENTIALS,
    SET_VALUE_OPERATION,
    CreateCredentialRequest,
    CredentialActions,
    CredentialPage,
    CredentialResource,
    CredentialValueRequest,
    DescribeCredentialRequest,
    ProposedChangeStates,
    ReleaseCredentialsRequest,
    ReleasedCredentials,
)
from .models import ErrorEnvelope

# A name outside the pattern is refused as an invalid request, before it reaches a record or a message.
_Name = Annotated[str, Path(pattern=CREDENTIAL_NAME_PATTERN)]
_READ_ERRORS: dict[int | str, dict[str, Any]] = {status: {"model": ErrorEnvelope} for status in (401, 403, 404, 422)}
_RELEASE_ERRORS: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorEnvelope} for status in (401, 403, 404, 409, 422, 500, 503)
}
_STATES_ERRORS: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorEnvelope} for status in (401, 403, 404, 422, 424, 500, 503)
}
# Let the release action return its authorization refusal when the header is absent.
_ClaimProof = Annotated[SecretStr | None, Header(alias=CLAIM_HEADER, include_in_schema=False)]
_RELEASE_CONTRACT = {
    "parameters": [
        {
            "in": "header",
            "name": CLAIM_HEADER,
            "required": True,
            "schema": {"type": "string", "format": "password", "writeOnly": True},
            "description": "The secret bound by the trusted worker when it claimed this execution or build.",
        }
    ]
}
_RunId = Annotated[str, Path(min_length=1, max_length=200)]
_ScheduleId = Annotated[str, Path(min_length=1, max_length=200)]
# An identifier of a build job: the Sync API makes them, so a text outside this pattern names no job.
_BuildJobId = Annotated[str, Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")]
_CHANGE_ERRORS: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorEnvelope} for status in (401, 403, 404, 409, 422, 503)
}


def credential_router(
    actions: CredentialActions,
    authenticate: Callable[..., Principal],
    idempotency_key: Callable[..., str],
    authenticate_worker: Callable[..., Principal],
) -> APIRouter:
    """Return the routes of the stored credentials: the routes for accounts and the three worker routes.

    ``authenticate_worker`` is ``app.require_worker``: it lets the ``worker`` account through and
    answers ``403 forbidden`` to every other account.
    """
    router = APIRouter()

    def manage(operation: str) -> Any:
        """Return the dependency that lets a holder of ``manage-credentials`` through, and records a refusal."""

        def require(principal: Annotated[Principal, Depends(authenticate)]) -> Principal:
            actions.require_permission(principal, MANAGE_CREDENTIALS, operation)
            return principal

        return Depends(require)

    @router.get("/credentials", responses=_READ_ERRORS)
    def list_credentials(
        _principal: Annotated[Principal, Depends(authenticate)],
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=MIN_LIMIT, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    ) -> CredentialPage:
        """Return one page of credentials sorted by name, with the names of their fields and no value."""
        return actions.list_credentials(offset, limit)

    @router.get("/credentials/{name}", responses=_READ_ERRORS)
    def read_credential(_principal: Annotated[Principal, Depends(authenticate)], name: _Name) -> CredentialResource:
        """Return one credential by its name, with the names of its fields and no value."""
        return actions.read_credential(name)

    @router.post("/credentials", status_code=201, response_model=CredentialResource, responses=_CHANGE_ERRORS)
    def create_credential(
        principal: Annotated[Principal, manage(CREATE_OPERATION)],
        key: Annotated[str, Depends(idempotency_key)],
        body: CreateCredentialRequest,
    ) -> JSONResponse:
        """Create a credential with its first value; the answer holds the names of its fields only."""
        status, content = actions.create(principal, body, key)
        return JSONResponse(status_code=status, content=content)

    @router.put("/credentials/{name}/value", response_model=CredentialResource, responses=_CHANGE_ERRORS)
    def set_credential_value(
        principal: Annotated[Principal, manage(SET_VALUE_OPERATION)],
        key: Annotated[str, Depends(idempotency_key)],
        name: _Name,
        body: CredentialValueRequest,
    ) -> JSONResponse:
        """Replace the whole set of fields of a credential; its revision goes up by one."""
        status, content = actions.set_value(principal, name, body, key)
        return JSONResponse(status_code=status, content=content)

    @router.patch("/credentials/{name}", response_model=CredentialResource, responses=_CHANGE_ERRORS)
    def describe_credential(
        principal: Annotated[Principal, manage(DESCRIBE_OPERATION)],
        key: Annotated[str, Depends(idempotency_key)],
        name: _Name,
        body: DescribeCredentialRequest,
    ) -> JSONResponse:
        """Replace the description of a credential; its revision stays."""
        status, content = actions.describe(principal, name, body, key)
        return JSONResponse(status_code=status, content=content)

    @router.delete("/credentials/{name}", status_code=204, response_class=Response, responses=_CHANGE_ERRORS)
    def delete_credential(
        principal: Annotated[Principal, manage(DELETE_OPERATION)],
        key: Annotated[str, Depends(idempotency_key)],
        name: _Name,
    ) -> Response:
        """Delete a credential that no latest version of a configuration and no schedule that is not deleted names.

        The refusal ``409 credential-in-use`` lists those configurations and schedules in
        ``details``. A deletion cannot be reversed.
        """
        status, _content = actions.delete(principal, name, key)
        return Response(status_code=status)

    @router.post(
        "/worker/runs/{run_id}/credentials",
        response_model=ReleasedCredentials,
        responses=_RELEASE_ERRORS,
        openapi_extra=_RELEASE_CONTRACT,
    )
    def release_credentials(
        principal: Annotated[Principal, Depends(authenticate_worker)],
        run_id: _RunId,
        body: ReleaseCredentialsRequest,
        proof: _ClaimProof = None,
    ) -> JSONResponse:
        """Return the values of the blocks that the stage of one claimed execution of the run needs.

        The answer is built here and not checked against the model again: an error of that
        check could quote a value.
        """
        released = actions.release(principal, run_id, body, proof=proof)
        return JSONResponse(status_code=200, content=released.model_dump(mode="json"))

    @router.post(
        "/worker/adapter-builds/{build_job_id}/credentials",
        response_model=ReleasedBuildAccess,
        responses=_RELEASE_ERRORS,
        openapi_extra=_RELEASE_CONTRACT,
    )
    def release_build_access(
        principal: Annotated[Principal, Depends(authenticate_worker)],
        build_job_id: _BuildJobId,
        body: ReleaseBuildAccessRequest,
        proof: _ClaimProof = None,
    ) -> JSONResponse:
        """Return the access values of one build job, each with the address it goes to (FR-069).

        The worker sends its identity and the secret it bound when it took the job. The answer is built here and not checked
        against the model again: an error of that check could quote a value.
        """
        released = actions.release_build_access(principal, build_job_id, body, proof=proof)
        return JSONResponse(status_code=200, content=released.model_dump(mode="json"))

    @router.post(
        "/worker/schedules/{schedule_id}/proposed-change-states",
        response_model=ProposedChangeStates,
        responses=_STATES_ERRORS,
    )
    def read_proposed_change_states(
        _principal: Annotated[Principal, Depends(authenticate_worker)],
        schedule_id: _ScheduleId,
    ) -> JSONResponse:
        """Return the state of each earlier proposed change of the schedule, read from Infrahub by the Sync API.

        The route declares no body, so nothing a request sends can change the address, the
        token or the proposed changes that are read. The answer holds the states only.
        """
        return JSONResponse(
            status_code=200, content=actions.proposed_change_states(schedule_id).model_dump(mode="json")
        )

    return router
