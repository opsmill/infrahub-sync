"""The form in which Infrahub takes relationships: the question to the server, and the change of an input."""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

import pytest
from infrahub_sdk.exceptions import ServerNotReachableError
from infrahub_sdk.schema import NodeSchemaAPI

from infrahub_sync.adapters.infrahub_relationship_input import (
    RELATIONSHIP_INPUT_QUERY,
    RelationshipInputUnreadableError,
    relationship_objects,
    takes_relationship_objects,
)
from tests.helpers.infrahub_graphql import relationship_input_answer

if TYPE_CHECKING:
    from tests.helpers.infrahub_graphql import InfrahubVersion

ROUTER = NodeSchemaAPI.model_validate(
    {
        "name": "Router",
        "namespace": "Test",
        "attributes": [{"name": "name", "kind": "Text"}, {"name": "description", "kind": "Text", "optional": True}],
        "relationships": [
            {"name": "site", "peer": "TestSite", "cardinality": "one", "optional": True},
            {"name": "tags", "peer": "TestTag", "cardinality": "many", "optional": True},
            {"name": "profiles", "peer": "CoreProfile", "cardinality": "many", "kind": "Profile", "optional": True},
        ],
    }
)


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
        pytest.param({}, id="no-answer"),
        pytest.param({"relationship_input": None}, id="type-missing"),
        pytest.param({"relationship_input": {"inputFields": None}}, id="not-an-input-type"),
        pytest.param({"relationship_input": {"inputFields": [None, {"name": "name"}]}}, id="field-missing"),
        pytest.param({"relationship_input": {"inputFields": [{"name": "members"}]}}, id="field-without-type"),
        pytest.param(_answer_with({"kind": "SCALAR", "ofType": None}), id="other-kind"),
        pytest.param(_answer_with({"kind": "NON_NULL", "ofType": None}), id="wrapper-without-type"),
    ],
)
def test_an_answer_that_names_neither_form_is_refused(answer: object) -> None:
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
        pytest.param("site", {"from_pool": {"id": "p"}}, {"peer": {"from_pool": {"id": "p"}}}, id="pool-peer"),
        pytest.param("tags", [{"id": "a"}, {"id": "b"}], {"peers": [{"id": "a"}, {"id": "b"}]}, id="many-peers"),
        pytest.param("tags", [], {"peers": []}, id="emptied-many"),
        pytest.param("profiles", [{"id": "profile-1"}], {"peers": [{"id": "profile-1"}]}, id="profiles"),
        pytest.param(
            "site",
            {"id": "site-1", "_relation__source": "s", "_relation__is_protected": True, "_relation__owner": "o"},
            {
                "peer": {"id": "site-1", "_relation__source": "s", "_relation__is_protected": True},
                "owners": [{"id": "o"}],
            },
            id="owner-of-one-peer",
        ),
        pytest.param(
            "tags",
            [{"id": "a", "_relation__owner": "o"}, {"id": "b"}, {"id": "c", "_relation__owner": "o"}],
            {"peers": [{"id": "a"}, {"id": "b"}, {"id": "c"}], "owners": [{"id": "o"}]},
            id="owner-of-several-peers",
        ),
    ],
)
def test_a_relationship_becomes_an_object_with_its_peers_and_their_owner(
    name: str, value: object, converted: object
) -> None:
    assert relationship_objects({name: value}, ROUTER) == {name: converted}


def test_the_other_fields_keep_their_value_and_the_input_is_not_changed() -> None:
    """A relationship that is not in the input stays out of it, because `peers: []` would empty it."""
    data = {
        "id": "router-1",
        "hfid": ["router-a"],
        "name": {"value": "router-a", "source": "s", "is_protected": True, "owner": "o"},
        "description": {"value": "$value_1", "source": "s"},
    }
    before = copy.deepcopy(data)

    converted = relationship_objects(data, ROUTER)

    assert converted == {
        "id": "router-1",
        "hfid": ["router-a"],
        "name": {"value": "router-a", "source": "s", "is_protected": True, "owners": [{"id": "o"}]},
        "description": {"value": "$value_1", "source": "s"},
    }
    assert data == before
