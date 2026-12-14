"""Answer the Infrahub adapter's raw mutation requests through a test client's `execute_graphql` (spec 040).

The adapter sends each planned write as an aliased mutation (`m0: <Kind>Create(...)`) through
`_post` of its client of mutation requests, and reads the raw answer (research R4). A test
client that records and answers writes in `execute_graphql` keeps doing so: `post_through_execute_graphql`
splits the request into one single mutation for each alias, in the shape `mutation { <Kind>Create(...) }`,
hands each to `execute_graphql`, and answers as Infrahub does, with `data` beside `errors` and
each error's `path[0]` naming its alias. An error that is not a `GraphQLError` (a transport or
authentication failure) is raised, as `_post` raises it.

`use_recording_client(adapter, client)` makes `client` the adapter's client of mutation
requests, so nothing is sent to a network address.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

import httpx
from infrahub_sdk.exceptions import GraphQLError

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClientSync

    from infrahub_sync.adapters.infrahub import InfrahubAdapter

_ALIAS_LINE = re.compile(r"^    (m\d+): (\w+)\($", re.MULTILINE)


def _alias_errors(exc: GraphQLError, alias: str) -> list[dict[str, Any]]:
    """The errors of a refused alias, each with `path` `[alias]`, as Infrahub answers them."""
    errors = [dict(error) for error in exc.errors if isinstance(error, dict)] or [{"message": exc.message}]
    return [{**error, "path": [alias]} for error in errors]


def post_through_execute_graphql(  # noqa: PLR0913, PLR0917  # the signature of `_post`, plus the client
    client: Any,  # noqa: ANN401
    url: str,
    payload: dict[str, Any],
    headers: dict[str, Any] | None = None,
    timeout: int | None = None,
    retry_state: object = None,
) -> httpx.Response:
    """Answer one raw mutation request with `client.execute_graphql`, one call for each alias."""
    del headers, timeout, retry_state
    query = payload["query"]
    variables = payload.get("variables") or {}
    request = httpx.Request("POST", url)
    matches = list(_ALIAS_LINE.finditer(query))
    if not matches:
        # A relationship delta: one mutation, no alias.
        try:
            data = client.execute_graphql(query=query, variables=variables, branch_name=client.default_branch)
        except GraphQLError as exc:
            return httpx.Response(200, json={"data": None, "errors": list(exc.errors)}, request=request)
        return httpx.Response(200, json={"data": data}, request=request)
    end = query.rindex("}")
    data_by_alias: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    for index, match in enumerate(matches):
        alias, name = match.group(1), match.group(2)
        body_end = matches[index + 1].start() if index + 1 < len(matches) else end
        single = "mutation {\n    " + name + "(" + query[match.end() : body_end] + "}\n"
        try:
            result = client.execute_graphql(query=single, variables=variables, branch_name=client.default_branch)
        except GraphQLError as exc:
            data_by_alias[alias] = None
            errors.extend(_alias_errors(exc, alias))
            continue
        data_by_alias[alias] = result.get(name) if isinstance(result, dict) else None
    body: dict[str, Any] = {"data": data_by_alias}
    if errors:
        body["errors"] = errors
    return httpx.Response(200, json=body, request=request)


def use_recording_client(adapter: InfrahubAdapter, client: InfrahubClientSync) -> None:
    """Send the adapter's mutation requests to `client`, whose `execute_graphql` answers each alias.

    `client` must be a test client that answers writes in `execute_graphql`; its `_post` is
    replaced on the instance, so its other requests are unchanged.
    """
    client._post = lambda url, payload, headers=None, timeout=None, retry_state=None: post_through_execute_graphql(
        client, url, payload, headers, timeout, retry_state
    )
    adapter._group_client = client
