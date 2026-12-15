"""The attribute kind `Float`, for a sync between two tools other than Infrahub.

Infrahub has no decimal attribute kind, so an Infrahub schema never declares `Float`. A destination
outside Sync can: its `read_destination_schema` snapshot declares `Float` for a decimal value, such as
a NetBox device `position` of 1.5, a latitude or a weight.

The decisions these tests pin:

- A `Float` field holds a Python `float`. A value read as an int (42), a decimal string ("1.50") or a
  `Decimal` becomes that float, so 42 and 42.0 are one value, and 1.5 and 1.50 are one value.
- NaN and the infinities are refused when the record is loaded: the plan's canonical JSON cannot hold
  them. -0.0 is stored as 0.0, so equal values encode to equal plan bytes.
- A `Float` attribute cannot identify a record: two tools can report the same decimal with a different
  binary rounding, and the same record would then be read as two. It can still be a member of a
  uniqueness constraint.
- An Infrahub `Number` attribute is unchanged: 42.0 becomes 42, and 1.5 is refused.
"""

from __future__ import annotations

import copy
from decimal import Decimal
from typing import Any

import pytest
from diffsync import Adapter, DiffSyncModel
from infrahub_sdk.schema.main import AttributeKind
from pydantic import ValidationError

from infrahub_sync import DiffSyncModelMixin, SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync.runtime_schema import (
    ATTRIBUTE_TYPE_DOMAIN,
    UnsupportedSchemaSemanticsError,
    build_runtime_models,
    normalize_destination_schema,
)


class _Model(DiffSyncModelMixin, DiffSyncModel):
    """The model base of a destination outside Sync."""


def _attribute(kind: str, *, optional: bool = True, default: Any = None, unique: bool = False) -> dict[str, Any]:  # noqa: ANN401
    return {"kind": kind, "optional": optional, "default_value": default, "unique": unique, "read_only": False}


SNAPSHOT: dict[str, Any] = {
    "DcimDevice": {
        "human_friendly_id": ["name__value"],
        "uniqueness_constraints": [["name__value"], ["rack__value", "position__value"]],
        "attributes": {
            "name": _attribute("Text", optional=False, unique=True),
            "rack": _attribute("Text"),
            "position": _attribute("Float"),
            "weight": _attribute("Float", optional=False),
            "latitude": _attribute("Float", default=2),
            "asn": _attribute("Number"),
        },
        "relationships": {},
    }
}


def _configuration(fields: list[str], *, identifiers: list[str] | None = None) -> SyncConfig:
    return SyncConfig(
        name="float-kind",
        source=SyncAdapter(name="netbox"),
        destination=SyncAdapter(name="peeringmanager"),
        schema_mapping=[
            SchemaMappingModel(
                name="DcimDevice",
                identifiers=identifiers,
                fields=[SchemaMappingField(name=name) for name in fields],
            )
        ],
    )


FIELDS = ["name", "rack", "position", "weight", "latitude", "asn"]


def _models(snapshot: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:  # noqa: ANN401
    configuration = _configuration(kwargs.pop("fields", FIELDS), **kwargs)
    return build_runtime_models(
        snapshot=normalize_destination_schema(snapshot or SNAPSHOT), configuration=configuration, model_base=_Model
    )


def _device(**values: Any) -> Any:  # noqa: ANN401
    return _models()["DcimDevice"](**{"name": "edge-1", "weight": 1.0, **values})


def test_float_is_an_admitted_kind_that_infrahub_does_not_declare() -> None:
    assert ATTRIBUTE_TYPE_DOMAIN["Float"] is not None
    # If Infrahub adds a decimal kind, the generator parity matrix of test_model_builder.py has to
    # cover it, and this test says so.
    assert "Float" not in AttributeKind.__members__.values()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(1.5, 1.5, id="float"),
        pytest.param(42.0, 42.0, id="integral-float"),
        pytest.param(42, 42.0, id="int"),
        pytest.param("1.50", 1.5, id="decimal-string"),
        pytest.param(Decimal("1.50"), 1.5, id="decimal"),
        pytest.param(-0.0, 0.0, id="negative-zero"),
    ],
)
def test_a_float_field_holds_a_float(value: Any, expected: float) -> None:  # noqa: ANN401
    device = _device(position=value)

    assert type(device.position) is float
    assert device.position == expected
    assert str(device.position) == str(expected)


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(float("nan"), id="nan"),
        pytest.param(float("inf"), id="infinity"),
        pytest.param(float("-inf"), id="negative-infinity"),
        pytest.param("nan", id="nan-string"),
        pytest.param("1,5", id="not-a-number"),
        pytest.param(True, id="boolean"),
    ],
)
def test_a_float_field_refuses_a_value_the_plan_cannot_hold(value: Any) -> None:  # noqa: ANN401
    with pytest.raises(ValidationError):
        _device(position=value)


def test_a_float_field_is_optional_or_required_as_the_schema_declares() -> None:
    model = _models()["DcimDevice"]

    assert model(name="edge-1", weight=3.25).position is None
    with pytest.raises(ValidationError):
        model(name="edge-1")


def test_an_integral_default_of_a_float_field_is_a_float() -> None:
    # Pydantic does not validate a default, so the builder converts it: a loaded 2 and a default 2
    # must encode the same way in the plan.
    latitude = _device().latitude

    assert type(latitude) is float
    assert str(latitude) == "2.0"


@pytest.mark.parametrize("default", [pytest.param("north", id="text"), pytest.param(True, id="boolean")])
def test_a_default_that_is_not_a_number_is_refused(default: Any) -> None:  # noqa: ANN401
    snapshot = copy.deepcopy(SNAPSHOT)
    snapshot["DcimDevice"]["attributes"]["latitude"]["default_value"] = default

    with pytest.raises(UnsupportedSchemaSemanticsError, match="latitude"):
        _models(snapshot)


def test_a_float_attribute_cannot_identify_a_record() -> None:
    with pytest.raises(UnsupportedSchemaSemanticsError, match="position"):
        _models(identifiers=["name", "position"])


def test_a_unique_float_attribute_is_refused_as_an_automatic_identifier() -> None:
    snapshot = copy.deepcopy(SNAPSHOT)
    snapshot["DcimDevice"]["attributes"]["name"]["unique"] = False
    snapshot["DcimDevice"]["attributes"]["weight"]["unique"] = True

    with pytest.raises(UnsupportedSchemaSemanticsError, match="weight"):
        _models(snapshot)


def test_a_float_attribute_can_be_a_member_of_a_uniqueness_constraint() -> None:
    model = _models()["DcimDevice"]

    assert model._identifiers == ("name",)
    assert "position" in model._attributes


@pytest.mark.parametrize(
    ("value", "expected"),
    [pytest.param(42, 42, id="int"), pytest.param(42.0, 42, id="integral-float")],
)
def test_a_number_field_keeps_its_integer_values(value: Any, expected: int) -> None:  # noqa: ANN401
    device = _device(asn=value)

    assert type(device.asn) is int
    assert device.asn == expected


def test_a_number_field_refuses_a_decimal_value() -> None:
    # What an Infrahub `Number` attribute does with a decimal source value, before and after `Float`.
    with pytest.raises(ValidationError):
        _device(asn=1.5)


# --- The comparison: a real DiffSync diff between two tools ---------------------------------------


def _adapter(models: dict[str, Any], rows: list[dict[str, Any]]) -> Adapter:
    adapter_class = type("_Side", (Adapter,), {"DcimDevice": models["DcimDevice"], "top_level": ["DcimDevice"]})
    adapter = adapter_class()
    for row in rows:
        adapter.add(models["DcimDevice"](**row))
    return adapter


def _changed(source_row: dict[str, Any], destination_row: dict[str, Any]) -> dict[str, Any]:
    models = _models()
    source = _adapter(models, [{"name": "edge-1", "weight": 1.0, **source_row}])
    destination = _adapter(models, [{"name": "edge-1", "weight": 1.0, **destination_row}])
    diff = destination.diff_from(source)
    return {
        name: element.get_attrs_diffs()
        for elements in diff.children.values()
        for name, element in elements.items()
        if element.action
    }


@pytest.mark.parametrize(
    ("source_value", "destination_value"),
    [
        pytest.param(1.5, "1.50", id="1.5-and-1.50"),
        pytest.param(1.5, Decimal("1.50"), id="1.5-and-decimal-1.50"),
        pytest.param(42, 42.0, id="42-and-42.0"),
        pytest.param(0.0, -0.0, id="0.0-and-negative-zero"),
    ],
)
def test_equal_decimal_values_hold_no_update(source_value: Any, destination_value: Any) -> None:  # noqa: ANN401
    assert _changed({"position": source_value}, {"position": destination_value}) == {}


def test_a_changed_decimal_value_is_an_update() -> None:
    assert _changed({"position": 2.25}, {"position": 2.5}) == {
        "edge-1": {"+": {"position": 2.25}, "-": {"position": 2.5}}
    }
