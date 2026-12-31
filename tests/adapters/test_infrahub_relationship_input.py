"""The form in which Infrahub takes relationships: the question to the server, and the change of an input."""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.exceptions import ServerNotReachableError

from infrahub_sync.infrahub_relationship_input import (
    RELATIONSHIP_INPUT_QUERY,
    RelationshipInputUnreadableError,
    owners_of_written_fields,
    relationship_objects,
    takes_relationship_objects,
)
from tests.helpers.infrahub_graphql import ROUTER_SCHEMA, relationship_input_answer

if TYPE_CHECKING:
    from tests.helpers.infrahub_graphql import InfrahubVersion


class _AnsweringClient:
    """An SDK client that answers every GraphQL request with one answer, or raises one error."""

    def __init__(self, answer: Any) -> None:  # noqa: ANN401
        self.answer = answer
        self.queries: list[str] = []

    def execute_graphql(self, *, query: str) -> Any:  # noqa: ANN401
        self.queries.append(query)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def _answer_with(field_type: object) -> dict[str, Any]:
    fields = [{"name": "name", "type": {"kind": "INPUT_OBJECT"}}, {"name": "members", "type": field_type}]
    return {"relationship_input": {"inputFields": fields}}


@pytest.mark.parametrize(("version", "takes_objects"), [("1.12", False), ("1.13", True)])
def test_the_answer_of_each_infrahub_version_says_its_form(version: InfrahubVersion, *, takes_objects: bool) -> None:
    client = _AnsweringClient(relationship_input_answer(version))

    assert takes_relationship_objects(client) is takes_objects  # ty: ignore[invalid-argument-type]
    assert client.queries == [RELATIONSHIP_INPUT_QUERY]


@pytest.mark.parametrize(("kind", "takes_objects"), [("LIST", False), ("INPUT_OBJECT", True)])
def test_a_required_field_says_its_form(kind: str, *, takes_objects: bool) -> None:
    client = _AnsweringClient(_answer_with({"kind": "NON_NULL", "ofType": {"kind": kind}}))

    assert takes_relationship_objects(client) is takes_objects  # ty: ignore[invalid-argument-type]


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param(None, id="null-answer"),
        pytest.param([], id="answer-not-an-object"),
        pytest.param({}, id="no-answer"),
        pytest.param({"relationship_input": None}, id="type-missing"),
        pytest.param({"relationship_input": {"inputFields": None}}, id="not-an-input-type"),
        pytest.param({"relationship_input": {"inputFields": [None]}}, id="null-field"),
        pytest.param({"relationship_input": {"inputFields": [{"name": "name"}]}}, id="field-missing"),
        pytest.param({"relationship_input": {"inputFields": [{"name": "members"}]}}, id="field-without-type"),
        pytest.param(_answer_with(None), id="field-with-null-type"),
        pytest.param(_answer_with({"kind": "SCALAR", "ofType": None}), id="other-kind"),
        pytest.param(_answer_with({"kind": "NON_NULL", "ofType": None}), id="wrapper-without-type"),
        pytest.param(_answer_with({"kind": "NON_NULL", "ofType": {"kind": "SCALAR"}}), id="other-required-kind"),
    ],
)
def test_an_answer_that_names_neither_form_is_refused(answer: object) -> None:
    """The form is never guessed: a write in the wrong form is refused by the server with its whole group."""
    with pytest.raises(RelationshipInputUnreadableError, match="`members` in the type `CoreStandardGroupCreateInput`"):
        takes_relationship_objects(_AnsweringClient(answer))  # ty: ignore[invalid-argument-type]


def test_an_error_of_the_request_is_not_replaced() -> None:
    error = ServerNotReachableError(address="http://infrahub.test")

    with pytest.raises(ServerNotReachableError) as raised:
        takes_relationship_objects(_AnsweringClient(error))  # ty: ignore[invalid-argument-type]

    assert raised.value is error


@pytest.mark.parametrize(
    ("name", "value", "converted"),
    [
        pytest.param("site", {"id": "site-1"}, {"peer": {"id": "site-1"}}, id="one-peer"),
        pytest.param("site", None, {"peer": None}, id="emptied-one-peer"),
        pytest.param(
            "tags", [{"id": "tag-1"}, {"id": "tag-2"}], {"peers": [{"id": "tag-1"}, {"id": "tag-2"}]}, id="many"
        ),
        pytest.param("tags", [], {"peers": []}, id="emptied-many"),
        pytest.param("member_of_groups", [{"id": "group-1"}], {"peers": [{"id": "group-1"}]}, id="groups"),
        pytest.param("profiles", [{"id": "profile-1"}], {"peers": [{"id": "profile-1"}]}, id="profiles"),
    ],
)
def test_a_relationship_becomes_an_object_with_its_peers(name: str, value: object, converted: object) -> None:
    assert relationship_objects({name: value}, ROUTER_SCHEMA) == {name: converted}


def test_only_the_relationships_of_the_input_change() -> None:
    """An absent relationship stays absent, because `peers: []` would empty it, and the input is not changed."""
    data = {
        "id": "router-1",
        "hfid": ["router-a"],
        "name": {"value": "router-a", "source": "account-1"},
        "site": {"id": "site-1", "_relation__source": "account-1"},
    }
    before = copy.deepcopy(data)

    converted = relationship_objects(data, ROUTER_SCHEMA)

    assert converted == {
        "id": "router-1",
        "hfid": ["router-a"],
        "name": {"value": "router-a", "source": "account-1"},
        "site": {"peer": {"id": "site-1", "_relation__source": "account-1"}},
    }
    assert data == before


def test_the_owner_of_a_create_moves_to_the_owners_of_each_field() -> None:
    """A null attribute was rendered without an owner, and `without_owners` names a relationship with a pool peer."""
    data = {
        "name": {"value": "router-a", "source": "account-1", "owner": "group-1"},
        "description": {"value": None},
        "site": {"peer": {"id": "site-1", "_relation__source": "account-1", "_relation__owner": "group-1"}},
        "tags": {"peers": [{"id": "tag-1"}, {"id": "tag-2", "_relation__owner": "group-1"}]},
        "profiles": {"peers": []},
    }
    before = copy.deepcopy(data)

    converted = owners_of_written_fields(data, ROUTER_SCHEMA, owner_id="group-1", without_owners={"tags"})

    owners = [{"id": "group-1"}]
    assert converted == {
        "name": {"value": "router-a", "source": "account-1", "owners": owners},
        "description": {"value": None},
        "site": {"peer": {"id": "site-1", "_relation__source": "account-1"}, "owners": owners},
        "tags": {"peers": [{"id": "tag-1"}, {"id": "tag-2"}]},
        "profiles": {"peers": [], "owners": owners},
    }
    assert data == before
