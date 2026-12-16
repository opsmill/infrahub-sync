"""Live checks of research R1 of spec 039: what Infrahub does with `Create`, `Update` and aliased requests.

The grouped writes of spec 039 send `<Kind>Create` and `<Kind>Update` instead of the upsert, several of
them as aliases of one request, through a raw request that reads the answer's `data` beside its
`errors` (research R4). Four facts about the server decide how that path is built, and no offline test
can settle them:

1. `<Kind>Update` with a cardinality-many relationship replaces the peer list, and `[]` empties it, as
   the upsert does (ADR 0012).
2. `<Kind>Update` with an id that matches no node is answered with `extensions.code` `NODE_NOT_FOUND`
   and `extensions.http_status` 404, and nothing is written.
3. In one request of aliased mutations where one is refused, the others are kept, the answer holds
   each alias's result in `data` beside `errors`, the refused alias's error names it in `path[0]`, the
   refused mutation wrote nothing, and the mutations ran in the order of the request.
4. How often 5 groups of 20 creates sent at the same time meet a transient database error (independent
   review E5). This check records a count; it asserts only that every alias got an answer and that the
   nodes that exist are the ones the answers confirmed.

Each request is rendered from SDK nodes with `_generate_input_data(exclude_hfid=True)` and
`_generate_mutation_query()`, as the adapter renders a planned write, and sent with `_post` of a second
client whose `Config` turns off the SDK's own resends (research R4).

Everything this module writes goes to a branch it creates and deletes, as the replace-set shrink test
does. The module skips itself without a configured destination. Run with::

    INFRAHUB_ADDRESS=http://127.0.0.1:8000 \\
    INFRAHUB_API_TOKEN=<token> \\
    uv run pytest -m integration -s tests/integration/test_infrahub_grouped_write_integration.py

`-s` shows the answers that research R1 records (one `R1 …` line for each fact).
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
import requests
from infrahub_sdk.graphql.renderers import (
    GRAPHQL_VARIABLE_TYPES,
    render_input_block,
    render_query_block,
    render_variables_to_string,
)
from infrahub_sdk.node.attribute import Attribute

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub_sdk import InfrahubClientSync
    from infrahub_sdk.node import InfrahubNodeSync, RelatedNodeSync, RelationshipManagerSync

pytestmark = pytest.mark.integration

TAG_KIND = "TestGroupedTag"
TEAM_KIND = "TestGroupedTeam"
MEMBERS_RELATIONSHIP = "members"
LEAD_RELATIONSHIP = "lead"
INDENTATION = 4

# Words that name a transient failure of the database in an error message: a deadlock, a lock that
# could not be taken, or a transaction the database asked the client to run again.
_TRANSIENT_PATTERN = re.compile(r"transient|deadlock|lock|retry|retried|ForsetiClient|LockClient", re.IGNORECASE)

_SCHEMA = {
    "version": "1.0",
    "nodes": [
        {
            "name": "GroupedTag",
            "namespace": "Test",
            "include_in_menu": False,
            "human_friendly_id": ["name__value"],
            "attributes": [{"name": "name", "kind": "Text", "unique": True}],
        },
        {
            "name": "GroupedTeam",
            "namespace": "Test",
            "include_in_menu": False,
            "human_friendly_id": ["name__value"],
            "attributes": [{"name": "name", "kind": "Text", "unique": True}],
            "relationships": [
                {"name": "members", "peer": TAG_KIND, "cardinality": "many", "kind": "Generic", "optional": True},
                {
                    "name": "lead",
                    "peer": TAG_KIND,
                    "cardinality": "one",
                    "kind": "Generic",
                    "optional": True,
                    "identifier": "testgroupedteam__lead",
                },
            ],
        },
    ],
}


@dataclass(frozen=True)
class GroupedScope:
    """The branch, the clients and the three tags that every check of this module uses."""

    client: InfrahubClientSync
    raw_client: InfrahubClientSync
    branch: str
    tag_ids: dict[str, str]
    suffix: str


@dataclass(frozen=True)
class Mutation:
    """One mutation of an aliased request: its name (`TestGroupedTagCreate`) and the node it writes."""

    name: str
    node: InfrahubNodeSync


def _env_or_skip() -> tuple[str, str]:
    address = os.environ.get("INFRAHUB_ADDRESS")
    token = os.environ.get("INFRAHUB_API_TOKEN")
    if not address or not token:
        pytest.skip("INFRAHUB_ADDRESS and INFRAHUB_API_TOKEN must be set")
    return address, token


def _make_client(address: str, token: str, branch: str | None = None, *, resends: bool = True) -> InfrahubClientSync:
    """A sync client; with `resends=False`, the copy of research R4 without the SDK's own resends."""
    from infrahub_sdk import Config, InfrahubClientSync

    settings: dict[str, Any] = {"address": address, "api_token": token}
    if branch is not None:
        settings["default_branch"] = branch
    config = Config(**settings)
    if not resends:
        config = config.model_copy(update={"rate_limit_retry_enabled": False, "retry_on_failure": False})
    return InfrahubClientSync(config=config)


def _await_schema_kinds(address: str, token: str, kinds: tuple[str, ...], branch: str, timeout: float = 90.0) -> None:
    """Wait until the destination serves every one of `kinds` on `branch` (see the shrink test)."""
    deadline = time.monotonic() + timeout
    while True:
        response = requests.get(f"{address}/api/schema?branch={branch}", headers={"X-INFRAHUB-KEY": token}, timeout=30)
        response.raise_for_status()
        missing = set(kinds) - {node["kind"] for node in response.json().get("nodes", [])}
        if not missing:
            return
        if time.monotonic() >= deadline:
            msg = f"The destination did not serve {sorted(missing)} within {timeout:.0f}s of the schema load."
            raise AssertionError(msg)
        time.sleep(1.0)


def _render_request(mutations: list[Mutation]) -> tuple[str, dict[str, Any]]:
    """Render one request with the alias `m<index>` for each mutation, as research R4 describes."""
    declared: dict[str, GRAPHQL_VARIABLE_TYPES] = {}
    values: dict[str, Any] = {}
    blocks: list[str] = []
    pad = " " * INDENTATION
    for index, mutation in enumerate(mutations):
        input_data = mutation.node._generate_input_data(exclude_hfid=True)
        declared.update(input_data["mutation_variables"])
        values.update(input_data["variables"])
        blocks.append(f"{pad}m{index}: {mutation.name}(")
        blocks.extend(render_input_block(data=input_data["data"], indentation=INDENTATION, offset=INDENTATION * 2))
        blocks.append(pad + "){")
        blocks.extend(
            render_query_block(
                data=mutation.node._generate_mutation_query(), indentation=INDENTATION, offset=INDENTATION * 2
            )
        )
        blocks.append(pad + "}")
    first_line = "mutation"
    if declared:
        first_line += f" ({render_variables_to_string(declared)})"
    query = "\n".join([first_line + " {", *blocks, "}"])
    return query, values


@dataclass(frozen=True)
class Answer:
    """Infrahub's answer to one aliased request: the HTTP status, the shedding headers and the JSON body."""

    status: int
    retry_after: str | None
    admission: str | None
    body: dict[str, Any] | None


def _send_raw(scope: GroupedScope, mutations: list[Mutation]) -> Answer:
    """Send the mutations as one aliased request through `_post`; a body that is not JSON is kept as None."""
    query, variables = _render_request(mutations)
    client = scope.raw_client
    response = client._post(
        url=client._graphql_url(branch_name=scope.branch),
        payload={"query": query, "variables": variables},
        headers=client._request_headers(tracker="mutation-planned-group"),
    )
    try:
        body = response.json()
    except ValueError:
        body = None
    return Answer(
        status=response.status_code,
        retry_after=response.headers.get("Retry-After"),
        admission=response.headers.get("X-Infrahub-Admission"),
        body=body if isinstance(body, dict) else None,
    )


def _send(scope: GroupedScope, mutations: list[Mutation]) -> tuple[int, dict[str, Any]]:
    """Send the mutations as one aliased request and return the status and the JSON body, which must exist."""
    answer = _send_raw(scope, mutations)
    assert answer.body is not None, f"HTTP {answer.status} without a JSON body"
    return answer.status, answer.body


def _tag(scope: GroupedScope, name: str) -> InfrahubNodeSync:
    return scope.client.create(kind=TAG_KIND, branch=scope.branch, data={"name": name})


def _team(scope: GroupedScope, name: str, member_ids: list[str], *, node_id: str | None = None) -> InfrahubNodeSync:
    """A team node built as new, as the adapter builds a planned write (research R2)."""
    node = scope.client.create(kind=TEAM_KIND, branch=scope.branch, data={"name": name, "members": member_ids})
    if node_id is not None:
        node.id = node_id
    return node


def _member_ids(scope: GroupedScope, team_id: str) -> set[str]:
    node = scope.client.get(kind=TEAM_KIND, id=team_id, branch=scope.branch, include=[MEMBERS_RELATIONSHIP])
    members: RelationshipManagerSync = getattr(node, MEMBERS_RELATIONSHIP)
    return set(members.peer_ids)


def _lead_id(scope: GroupedScope, team_id: str) -> str | None:
    node = scope.client.get(kind=TEAM_KIND, id=team_id, branch=scope.branch, include=[LEAD_RELATIONSHIP])
    lead: RelatedNodeSync | None = getattr(node, LEAD_RELATIONSHIP)
    return lead.id if lead else None


def _names(scope: GroupedScope, kind: str) -> list[str]:
    nodes = scope.client.filters(kind=kind, branch=scope.branch, populate_store=False)
    return sorted(_name_of(node) for node in nodes)


def _name_of(node: InfrahubNodeSync) -> str:
    name = node.name
    assert isinstance(name, Attribute)
    return str(name.value)


def _record(fact: str, answer: dict[str, Any]) -> None:
    """Print one line that research R1 records; shown with `-s`."""
    print(f"\nR1 {fact}: {json.dumps(answer, sort_keys=True, default=str)}")  # noqa: T201


@pytest.fixture(scope="module")
def grouped_scope() -> Iterator[GroupedScope]:
    """A branch of this module's own, holding the schema and three tags; deleted at the end."""
    address, token = _env_or_skip()
    suffix = uuid.uuid4().hex[:8]
    branch = f"grouped-{suffix}"
    lifecycle_client = _make_client(address, token)
    lifecycle_client.branch.create(branch_name=branch, sync_with_git=False)
    try:
        response = requests.post(
            f"{address}/api/schema/load?branch={branch}",
            headers={"X-INFRAHUB-KEY": token, "Content-Type": "application/json"},
            json={"schemas": [_SCHEMA]},
            timeout=60,
        )
        response.raise_for_status()
        _await_schema_kinds(address, token, (TAG_KIND, TEAM_KIND), branch=branch)
        client = _make_client(address, token, branch=branch)
        client.schema.all(branch=branch)
        tag_ids: dict[str, str] = {}
        for index in range(3):
            name = f"grouped-tag-{suffix}-{index}"
            tag = client.create(kind=TAG_KIND, branch=branch, data={"name": name})
            tag.save()
            assert tag.id is not None
            tag_ids[name] = tag.id
        raw_client = _make_client(address, token, branch=branch, resends=False)
        yield GroupedScope(client=client, raw_client=raw_client, branch=branch, tag_ids=tag_ids, suffix=suffix)
    finally:
        lifecycle_client.branch.delete(branch)


def test_update_replaces_and_empties_a_cardinality_many_peer_list(grouped_scope: GroupedScope) -> None:
    """Fact 1: `<Kind>Update` with `members` shrinks 3 → 1 → 0 peers, read back from Infrahub.

    `lead`, an optional cardinality-one relationship that the node built as new does not carry, must
    stay as it was: the update renders no `null` for it (research R2, ADR 0012).
    """
    scope = grouped_scope
    names = sorted(scope.tag_ids)
    all_ids = [scope.tag_ids[name] for name in names]
    team_name = f"grouped-team-{scope.suffix}-shrink"

    status, body = _send(scope, [Mutation(f"{TEAM_KIND}Create", _team(scope, team_name, all_ids))])
    assert status == 200, body
    assert "errors" not in body, body
    team_id = body["data"]["m0"]["object"]["id"]
    assert _member_ids(scope, team_id) == set(all_ids), "Precondition: the team must hold the three peers."

    team = scope.client.get(kind=TEAM_KIND, id=team_id, branch=scope.branch)
    team.lead = all_ids[-1]
    team.save()
    assert _lead_id(scope, team_id) == all_ids[-1], "Precondition: `lead` must be set before the updates."

    status, body = _send(scope, [Mutation(f"{TEAM_KIND}Update", _team(scope, team_name, all_ids[:1], node_id=team_id))])
    assert status == 200, body
    assert "errors" not in body, body
    assert body["data"]["m0"]["object"]["id"] == team_id
    after_shrink = _member_ids(scope, team_id)
    lead_after_shrink = _lead_id(scope, team_id)

    status, body = _send(scope, [Mutation(f"{TEAM_KIND}Update", _team(scope, team_name, [], node_id=team_id))])
    assert status == 200, body
    assert "errors" not in body, body
    after_empty = _member_ids(scope, team_id)
    lead_after_empty = _lead_id(scope, team_id)

    _record(
        "fact 1",
        {
            "after_3_to_1": len(after_shrink),
            "after_1_to_0": len(after_empty),
            "lead_kept": lead_after_shrink == lead_after_empty == all_ids[-1],
        },
    )
    assert after_shrink == {all_ids[0]}, (
        f"`{TEAM_KIND}Update` with one peer left {sorted(after_shrink)}: Update merges the peer list "
        "instead of replacing it, and research R1's merge branch applies."
    )
    assert after_empty == set(), f"`{TEAM_KIND}Update` with `members: []` left {sorted(after_empty)}."
    assert lead_after_shrink == lead_after_empty == all_ids[-1], "An Update cleared the unmapped `lead`."


def test_update_with_an_unknown_id_is_refused_as_not_found_and_writes_nothing(grouped_scope: GroupedScope) -> None:
    """Fact 2: the answer to `<Kind>Update` with an id that matches no node, and that nothing is written."""
    scope = grouped_scope
    team_name = f"grouped-team-{scope.suffix}-stale"
    stale = str(uuid.uuid4())
    assert scope.client.get(kind=TEAM_KIND, id=stale, branch=scope.branch, raise_when_missing=False) is None
    teams_before = _names(scope, TEAM_KIND)
    member_id = scope.tag_ids[min(scope.tag_ids)]

    status, body = _send(scope, [Mutation(f"{TEAM_KIND}Update", _team(scope, team_name, [member_id], node_id=stale))])

    errors = body.get("errors") or []
    extensions = [error.get("extensions") or {} for error in errors]
    _record(
        "fact 2",
        {
            "http_status_of_response": status,
            "data": body.get("data"),
            "paths": [error.get("path") for error in errors],
            "extensions": extensions,
            "messages": [error.get("message") for error in errors],
        },
    )
    assert len(errors) == 1, body
    assert errors[0].get("path") == ["m0"], body
    assert extensions[0].get("code") == "NODE_NOT_FOUND", body
    assert extensions[0].get("http_status") == 404, body
    # The stale-id refusal also requires the error to name the update's own id (research R1).
    assert (extensions[0].get("data") or {}).get("identifier") == stale, body
    assert (body.get("data") or {}).get("m0") is None, body
    assert scope.client.get(kind=TEAM_KIND, id=stale, branch=scope.branch, raise_when_missing=False) is None
    assert _names(scope, TEAM_KIND) == teams_before, "A refused Update with an unknown id created a team."


def test_a_refused_alias_keeps_the_others_and_the_answer_holds_data_beside_errors(
    grouped_scope: GroupedScope,
) -> None:
    """Fact 3: three aliased Creates, the second refused by the uniqueness of `name`.

    `m1` creates the name that `m0` creates. Its refusal proves that `m0` was written and committed
    before `m1` ran, so the aliases ran in the order of the request. `m2` refers to the tag of `m0` by
    its human-friendly ID, so it proves that `m0` ran before `m2` too.
    """
    scope = grouped_scope
    first = f"grouped-tag-{scope.suffix}-first"
    third_team = f"grouped-team-{scope.suffix}-third"
    tags_before = _names(scope, TAG_KIND)
    teams_before = _names(scope, TEAM_KIND)

    third = scope.client.create(
        kind=TEAM_KIND, branch=scope.branch, data={"name": third_team, "members": [{"hfid": [first]}]}
    )
    status, body = _send(
        scope,
        [
            Mutation(f"{TAG_KIND}Create", _tag(scope, first)),
            Mutation(f"{TAG_KIND}Create", _tag(scope, first)),
            Mutation(f"{TEAM_KIND}Create", third),
        ],
    )

    data = body.get("data") or {}
    errors = body.get("errors") or []
    _record(
        "fact 3",
        {
            "http_status_of_response": status,
            "data_keys": list(data),
            "data_m1": data.get("m1"),
            "m0_confirmed": bool((data.get("m0") or {}).get("object", {}).get("id")),
            "m2_confirmed": bool((data.get("m2") or {}).get("object", {}).get("id")),
            "paths": [error.get("path") for error in errors],
            "extensions": [error.get("extensions") for error in errors],
            "messages": [error.get("message") for error in errors],
        },
    )
    assert status == 200, body
    assert "data" in body, f"The answer holds no `data` beside its `errors`: {body}"
    assert len(errors) == 1, body
    assert errors[0].get("path", [None])[0] == "m1", body
    assert data.get("m1") is None, body
    first_id = data["m0"]["object"]["id"]
    team_id = data["m2"]["object"]["id"]

    tags_after = _names(scope, TAG_KIND)
    assert tags_after == sorted([*tags_before, first]), (
        f"The refused alias wrote a tag, or the kept alias did not: {tags_before} -> {tags_after}"
    )
    assert _names(scope, TEAM_KIND) == sorted([*teams_before, third_team])
    assert _name_of(scope.client.get(kind=TAG_KIND, id=first_id, branch=scope.branch)) == first
    assert _member_ids(scope, team_id) == {first_id}, "`m2` did not find the tag that `m0` wrote before it."


def _concurrent_round(scope: GroupedScope, round_index: int, groups: int, size: int) -> dict[str, Any]:
    """Send `groups` requests of `size` tag creates at the same time; count what the answers say."""

    def send_group(group_index: int) -> tuple[Answer, list[str]]:
        names = [f"grouped-load-{scope.suffix}-{round_index}-{group_index}-{index}" for index in range(size)]
        return _send_raw(scope, [Mutation(f"{TAG_KIND}Create", _tag(scope, name)) for name in names]), names

    with ThreadPoolExecutor(max_workers=groups) as pool:
        results = list(pool.map(send_group, range(groups)))

    confirmed: list[str] = []
    refused_messages: list[str] = []
    unanswered = 0
    statuses: list[int] = []
    shed: list[dict[str, Any]] = []
    for answer, names in results:
        statuses.append(answer.status)
        body = answer.body
        if answer.status != 200 or body is None:
            # A shed or failed group (HTTP 429 or another status): counted, not read as GraphQL.
            shed.append({"status": answer.status, "retry_after": answer.retry_after, "admission": answer.admission})
            continue
        data = body.get("data") or {}
        refused_aliases = {error.get("path", [None])[0] for error in body.get("errors") or []}
        refused_messages.extend(str(error.get("message")) for error in body.get("errors") or [])
        for index, name in enumerate(names):
            alias = f"m{index}"
            if (data.get(alias) or {}).get("object", {}).get("id"):
                confirmed.append(name)
            elif alias not in refused_aliases:
                unanswered += 1
    return {
        "statuses": statuses,
        "confirmed": confirmed,
        "refused_messages": refused_messages,
        "unanswered": unanswered,
        "shed": shed,
    }


def test_five_groups_of_creates_sent_at_the_same_time_count_transient_database_errors(
    grouped_scope: GroupedScope,
) -> None:
    """Fact 4 (independent review E5): 5 groups of 20 creates at the same time, 10 times."""
    scope = grouped_scope
    groups, size, rounds = 5, 20, 10
    confirmed: list[str] = []
    refused_messages: list[str] = []
    unanswered = 0
    statuses: list[int] = []
    shed: list[dict[str, Any]] = []
    started = time.monotonic()
    for round_index in range(rounds):
        outcome = _concurrent_round(scope, round_index, groups, size)
        confirmed.extend(outcome["confirmed"])
        refused_messages.extend(outcome["refused_messages"])
        unanswered += outcome["unanswered"]
        statuses.extend(outcome["statuses"])
        shed.extend(outcome["shed"])
    elapsed = time.monotonic() - started

    transient = [message for message in refused_messages if _TRANSIENT_PATTERN.search(message)]
    load_names = [name for name in _names(scope, TAG_KIND) if name.startswith(f"grouped-load-{scope.suffix}-")]
    _record(
        "fact 4",
        {
            "requests": groups * rounds,
            "creates": groups * size * rounds,
            "confirmed": len(confirmed),
            "refused": len(refused_messages),
            "transient": len(transient),
            "unanswered": unanswered,
            "statuses": sorted(set(statuses)),
            "shed_groups": shed,
            "distinct_refusals": sorted(set(refused_messages))[:10],
            "seconds": round(elapsed, 1),
        },
    )
    assert unanswered == 0, "An alias of a group answered with HTTP 200 got neither an id nor an error naming it."
    if shed:
        # A shed group's creates are not known to be written, so only the confirmed ones are checked.
        assert set(confirmed) <= set(load_names), "A create that the answer confirmed does not exist."
        return
    assert sorted(load_names) == sorted(confirmed), (
        "The tags that exist are not the ones the answers confirmed: a refused create wrote, or a confirmed one "
        "is missing."
    )


# ---------------------------------------------------------------------------------------
# T031: a grouped apply stopped after some groups, then resumed (research R10)
# ---------------------------------------------------------------------------------------

SEAT_KIND = "TestGroupedSeat"
RESUME_TAGS = 30
RESUME_TEAMS = 20
RESUME_SEATS = 25

# A seat's human-friendly ID crosses its relationship to a team, so the resume filters it on the
# resolved team's id and on its label (research R10). A key of relationships alone cannot be
# written by Sync: Infrahub accepts only the relationship's name in a uniqueness constraint, and
# the create coverage check refuses such a component (research R10, finding of T031).
_SEAT_NODE = {
    "name": "GroupedSeat",
    "namespace": "Test",
    "include_in_menu": False,
    "human_friendly_id": ["team__name__value", "label__value"],
    "attributes": [{"name": "label", "kind": "Text"}],
    "relationships": [
        {
            "name": "team",
            "peer": TEAM_KIND,
            "cardinality": "one",
            "kind": "Generic",
            "optional": False,
            "identifier": "testgroupedseat__team",
        }
    ],
}


@dataclass(frozen=True)
class ResumeScope:
    """A branch of its own, and an adapter on it whose lineage is resolved, at 20 and 5."""

    client: InfrahubClientSync
    adapter: Any
    branch: str
    suffix: str


class _StopAfter:
    """A progress observer that asks the apply to stop before its group number `groups + 1`."""

    def __init__(self, groups: int | None) -> None:
        self.groups = groups
        self.asked = 0
        self.committed_positions: list[int] = []
        self.calls: list[tuple[str, int]] = []

    def committed(self, index: int, operation: object) -> None:
        del operation
        self.committed_positions.append(index)

    def kind_finished(self, index: int) -> None:
        self.calls.append(("kind_finished", index))

    def stopped(self, index: int) -> None:
        self.calls.append(("stopped", index))

    def should_stop(self) -> bool:
        self.asked += 1
        return self.groups is not None and self.asked > self.groups


@pytest.fixture
def resume_scope() -> Iterator[ResumeScope]:
    from infrahub_sync.adapters.infrahub import InfrahubAdapter
    from infrahub_sync.configuration.infrahub_lineage import InfrahubLineageSettings

    address, token = _env_or_skip()
    suffix = uuid.uuid4().hex[:8]
    branch = f"grouped-resume-{suffix}"
    lifecycle_client = _make_client(address, token)
    lifecycle_client.branch.create(branch_name=branch, sync_with_git=False)
    try:
        schema = {**_SCHEMA, "nodes": [*_SCHEMA["nodes"], _SEAT_NODE]}
        response = requests.post(
            f"{address}/api/schema/load?branch={branch}",
            headers={"X-INFRAHUB-KEY": token, "Content-Type": "application/json"},
            json={"schemas": [schema]},
            timeout=60,
        )
        response.raise_for_status()
        _await_schema_kinds(address, token, (TAG_KIND, TEAM_KIND, SEAT_KIND), branch=branch)
        client = _make_client(address, token, branch=branch)
        adapter = InfrahubAdapter.__new__(InfrahubAdapter)
        adapter.client = client
        adapter.schema = client.schema.all(branch=branch)
        adapter.lineage_settings = InfrahubLineageSettings()
        adapter.write_settings = {"write_batch_size": 20, "write_concurrency": 5}
        adapter.resolve_lineage()
        yield ResumeScope(client=client, adapter=adapter, branch=branch, suffix=suffix)
    finally:
        lifecycle_client.branch.delete(branch)


def _planned(kind: str, identity: dict[str, Any], payload: dict[str, Any], tier: int, references: list[Any]) -> Any:  # noqa: ANN401
    from infrahub_sync.plan.identity import canonical_identity, operation_id
    from infrahub_sync.plan.models import PlannedOperation

    canonical = canonical_identity(identity, kind=kind)
    return PlannedOperation(
        operation_id=operation_id("create", kind, canonical),
        action="create",
        kind=kind,
        identity=canonical,
        tier=tier,
        payload=payload,
        relationships=references or None,
    )


def _team_operation(name: str, tags: list[str], index: int) -> Any:  # noqa: ANN401
    """A team with two members and a lead, taken from `tags` in turn."""
    from infrahub_sync.plan.models import RelationshipReference

    members = [{"name": tags[index % RESUME_TAGS]}, {"name": tags[(index + 1) % RESUME_TAGS]}]
    lead = [{"name": tags[(index + 2) % RESUME_TAGS]}]
    return _planned(
        TEAM_KIND,
        {"name": name},
        {"name": name},
        1,
        [
            RelationshipReference(field=MEMBERS_RELATIONSHIP, peer_kind=TAG_KIND, cardinality="many", peers=members),
            RelationshipReference(field=LEAD_RELATIONSHIP, peer_kind=TAG_KIND, cardinality="one", peers=lead),
        ],
    )


def _resume_plan(suffix: str) -> list[Any]:
    """30 tags, 45 teams with two members and a lead each, and 25 seats keyed on their team and label."""
    from infrahub_sync.plan.models import RelationshipReference

    tag = [f"resume-tag-{suffix}-{index}" for index in range(RESUME_TAGS)]
    team = [f"resume-team-{suffix}-{index}" for index in range(RESUME_TEAMS + RESUME_SEATS)]
    operations = [_planned(TAG_KIND, {"name": name}, {"name": name}, 0, []) for name in tag]
    operations.extend(_team_operation(name, tag, index) for index, name in enumerate(team))
    for index in range(RESUME_SEATS):
        team_name = team[RESUME_TEAMS + index]
        operations.append(
            _planned(
                SEAT_KIND,
                {"team": {"peer_kind": TEAM_KIND, "identity": {"name": team_name}}, "label": f"seat-{index}"},
                {"label": f"seat-{index}"},
                2,
                [
                    RelationshipReference(
                        field="team", peer_kind=TEAM_KIND, cardinality="one", peers=[{"name": team_name}]
                    )
                ],
            )
        )
    return operations


def _apply(scope: ResumeScope, operations: list[Any], progress: _StopAfter, *, resume: bool) -> Any:  # noqa: ANN401
    from infrahub_sync.potenda import OPERATIONAL_APPLY_FAILURES
    from infrahub_sync.potenda.grouped_apply import ApplyHooks, apply_in_groups
    from tests.plan.ownership_fixtures import granted_ownership

    return apply_in_groups(
        destination=scope.adapter,
        operations=operations,
        first=0,
        peers=scope.adapter.new_peer_resolver(),
        ownership=granted_ownership(),
        run_id="20261215T1000-0a1b2c3d",
        written_before=0,
        hooks=ApplyHooks(
            operational=OPERATIONAL_APPLY_FAILURES,
            report=lambda call: bool(call(progress)),
            summarize=lambda exc: type(exc).__name__,
            describe=lambda exc, _record: (type(exc).__name__, "see the record", None),
        ),
        resume=resume,
    )


def _source_query(kind: str, fields: str) -> str:
    return f"{{ {kind} {{ count edges {{ node {{ id {fields} }} }} }} }}"


def test_a_grouped_apply_stopped_after_some_groups_resumes_without_creating_a_node_twice(  # noqa: PLR0914  # one live scenario, read back in full
    resume_scope: ResumeScope,
) -> None:
    """T031, independent review E9: stop at 20 and 5 after four groups, resume from the first operation."""
    from infrahub_sync.potenda.apply_progress import ApplyProgressLostError

    scope = resume_scope
    operations = _resume_plan(scope.suffix)
    mutations: dict[str, str] = {}
    prepare = scope.adapter.prepare_planned_write

    def recording_prepare(**kwargs: Any) -> Any:  # noqa: ANN401
        write = prepare(**kwargs)
        mutations[write.operation.operation_id] = write.mutation
        return write

    scope.adapter.prepare_planned_write = recording_prepare

    # Groups: tags 20 and 10, teams 20, 20 and 5, seats 20 and 5. Stopping before the seventh group
    # leaves every tag and team and 20 seats written; a resume from the first operation, as after a
    # worker killed before its first save, finds them, and creates the last 5 seats.
    with pytest.raises(ApplyProgressLostError) as stopped:
        _apply(scope, operations, _StopAfter(6), resume=False)
    # The last group was prepared before the stop, so only the record says what was written.
    written_first = set(stopped.value.apply_record.applied_operations)
    mutations.clear()

    record = _apply(scope, operations, _StopAfter(None), resume=True)

    assert record.failed_operation is None
    assert record.applied_operations == tuple(operation.operation_id for operation in operations)
    assert len(written_first) == RESUME_TAGS + RESUME_TEAMS + RESUME_SEATS + 20
    for operation in operations:
        expected = "Update" if operation.operation_id in written_first else "Create"
        assert mutations[operation.operation_id] == f"{operation.kind}{expected}", operation.identity
    client = scope.client
    counts = {kind: len(client.filters(kind=kind, populate_store=False)) for kind in (TAG_KIND, TEAM_KIND, SEAT_KIND)}
    assert counts == {TAG_KIND: RESUME_TAGS, TEAM_KIND: RESUME_TEAMS + RESUME_SEATS, SEAT_KIND: RESUME_SEATS}

    tag_ids = {_name_of(node): node.id for node in client.filters(kind=TAG_KIND, populate_store=False)}
    teams = client.filters(kind=TEAM_KIND, populate_store=False, include=[MEMBERS_RELATIONSHIP])
    team_ids = {_name_of(node): node.id for node in teams}
    planned_teams = {op.identity["name"]: op for op in operations if op.kind == TEAM_KIND}
    for node in teams:
        planned = planned_teams[_name_of(node)]
        members, lead = planned.relationships
        assert set(getattr(node, MEMBERS_RELATIONSHIP).peer_ids) == {tag_ids[peer["name"]] for peer in members.peers}
        assert getattr(node, LEAD_RELATIONSHIP).id == tag_ids[lead.peers[0]["name"]]

    lineage_source = scope.adapter.lineage.source.id
    answer = client.execute_graphql(
        query=_source_query(
            SEAT_KIND, "label { value source { id } } team { node { id } properties { source { id } } }"
        )
    )[SEAT_KIND]
    seats = {edge["node"]["team"]["node"]["id"]: edge["node"] for edge in answer["edges"]}
    for index, operation in enumerate(op for op in operations if op.kind == SEAT_KIND):
        seat = seats[team_ids[operation.identity["team"]["identity"]["name"]]]
        assert seat["label"]["value"] == f"seat-{index}"
        assert seat["label"]["source"]["id"] == lineage_source
        assert seat["team"]["properties"]["source"]["id"] == lineage_source
    _record("T031 resume", {"written_before_the_stop": len(written_first), "operations": len(operations)})


def test_a_resume_refuses_a_node_this_import_did_not_write(resume_scope: ResumeScope) -> None:
    """Spec D13: a tag created outside the import holds no source, so the resume refuses its create."""
    from infrahub_sync.plan.errors import CreateNodeExistsError, OperationApplyFailedError

    scope = resume_scope
    name = f"outside-tag-{scope.suffix}"
    outside = scope.client.create(kind=TAG_KIND, data={"name": name})
    outside.save()
    operation = _planned(TAG_KIND, {"name": name}, {"name": name}, 0, [])

    with pytest.raises(OperationApplyFailedError) as raised:
        _apply(scope, [operation], _StopAfter(None), resume=True)

    assert isinstance(raised.value.__cause__, CreateNodeExistsError)
    assert outside.id in str(raised.value.__cause__)
    [failed] = raised.value.apply_record.failed_operations
    assert failed.wrote is False
    assert len(scope.client.filters(kind=TAG_KIND, populate_store=False, name__value=name)) == 1
