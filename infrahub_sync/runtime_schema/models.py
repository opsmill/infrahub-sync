"""Per-side, per-run DiffSync model classes built in memory from one snapshot.

Construction reproduces the shipping generator exactly inside the closed attribute-kind
domain below: the same identifiers, the same ``_attributes``, the same annotations and
defaults, and the same generated-equivalent intermediate base that owns ``local_id`` and
``local_data`` only when the resolved model base does not already carry them. Field
inclusion and identity come from the generator's own helpers, so the two mechanisms
cannot drift apart; only the materialization differs — ``type(...)`` instead of rendered
text.

One kind sits outside that parity: ``Float``, a decimal value. Infrahub has no decimal
attribute kind, so the generator never renders one; only a destination outside Sync declares
it in its schema snapshot. A ``Float`` field holds a finite Python ``float``: a value read as
an int, a decimal string or a ``Decimal`` becomes that float, so 42 and 42.0 are one value,
-0.0 is stored as 0.0, and NaN and the infinities are refused at load, because the plan's
canonical JSON cannot hold them. A ``Float`` attribute cannot identify a record: two tools
can round the same decimal differently, and the same record would then be read as two.

No ``_children`` mapping is emitted, matching the generator: saved-plan derivation
refuses nested child diffs, so runtime construction must not activate them.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING, Annotated, Any, cast

from pydantic import AfterValidator, AllowInfNan, BeforeValidator, TypeAdapter, ValidationError

from infrahub_sync.generator import get_attributes, get_identifiers, has_field, has_node

from .domain import NormalizedAttribute, NormalizedKind, NormalizedRelationship
from .errors import UnsupportedSchemaSemanticsError

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from diffsync import DiffSyncModel
    from infrahub_sdk.schema import NodeSchema

    from infrahub_sync import SyncConfig

    from .domain import DestinationSchemaSnapshot


def _refuse_boolean(value: Any) -> Any:
    """Refuse a boolean, which pydantic would otherwise read as 1.0 or 0.0."""
    if isinstance(value, bool):
        msg = "a boolean is not a decimal value"
        raise ValueError(msg)  # noqa: TRY004 - pydantic reports a ValueError as a validation error
    return value


def _positive_zero(value: float) -> float:
    """Store -0.0 as 0.0: the two compare equal, so they must encode to the same plan bytes."""
    return value + 0.0


# A finite float that is not a boolean. `AllowInfNan(allow_inf_nan=False)` refuses NaN and the
# infinities, also as strings.
FLOAT_VALUE = Annotated[
    float, BeforeValidator(_refuse_boolean), AllowInfNan(allow_inf_nan=False), AfterValidator(_positive_zero)
]

# The kinds an Infrahub schema never declares: only a destination outside Sync declares them,
# so the generator has no rendering of them.
NON_INFRAHUB_ATTRIBUTE_KINDS = frozenset({"Float"})

# String-like kinds handled by the generator's fallback are listed explicitly here.
ATTRIBUTE_TYPE_DOMAIN: Mapping[str, Any] = MappingProxyType(
    {
        "Text": str,
        "Email": str,
        "URL": str,
        "Color": str,
        "TextArea": str,
        "DateTime": str,
        "HashedPassword": str,
        "Dropdown": str,
        "MacAddress": str,
        "IPHost": str,
        "IPNetwork": str,
        "Number": int,
        "Float": FLOAT_VALUE,
        "Boolean": bool,
        "Checkbox": bool,
        "List": list[Any],
    }
)

_REQUIRED = object()


def _attribute_field(attribute: NormalizedAttribute, *, kind: str) -> tuple[Any, Any]:
    """Return the annotation and default the generator would render for an attribute."""
    try:
        python_type = ATTRIBUTE_TYPE_DOMAIN[attribute.kind]
    except KeyError:
        msg = (
            f"destination kind {kind!r} maps attribute {attribute.name!r} of kind "
            f"{attribute.kind!r}, which is outside the supported attribute kinds"
        )
        raise UnsupportedSchemaSemanticsError(msg) from None
    if not attribute.optional:
        return python_type, _REQUIRED
    # The snapshot holds the default immutably; a model field's default has to be the
    # mutable value the generated file would have written.
    default = attribute.mutable_default()
    if attribute.kind == "Float" and default is not None:
        # Pydantic does not validate a default, so a declared 2 would stay an int and encode
        # as `2` where a loaded 2 encodes as `2.0`.
        default = _float_default(attribute, kind=kind, default=default)
    return python_type | None, default


def _float_default(attribute: NormalizedAttribute, *, kind: str, default: Any) -> float:
    """Return the declared default of a ``Float`` attribute as the float a loaded value would be."""
    try:
        converted = TypeAdapter(FLOAT_VALUE).validate_python(default)
    except ValidationError:
        converted = None
    if converted is None:
        msg = (
            f"destination kind {kind!r} declares attribute {attribute.name!r} of kind 'Float' "
            f"with a default that is not a finite number"
        )
        raise UnsupportedSchemaSemanticsError(msg)
    return converted


def float_identifiers(node: NormalizedKind, identifiers: Iterable[str]) -> list[str]:
    """Return the ``Float`` attributes among the identifiers of a kind, sorted by name.

    A decimal value cannot identify a record: two tools can report the same decimal with a
    different binary rounding, and the same record would then be read as two records.
    """
    selected = set(identifiers)
    return sorted(
        attribute.name for attribute in node.attributes if attribute.kind == "Float" and attribute.name in selected
    )


def float_identifiers_reason(kind: str, floats: list[str]) -> str:
    """Explain why the ``Float`` identifiers of a kind are refused, and what to change."""
    return (
        f"destination kind {kind!r} identifies its records by the attribute(s) {floats!r} of kind 'Float', "
        "and a decimal value cannot identify a record; set the identifiers of this kind in the schema "
        "mapping to attributes of another kind"
    )


def _refuse_float_identifiers(node: NormalizedKind, identifiers: list[str]) -> None:
    """Refuse a ``Float`` attribute among the identifiers of a kind."""
    floats = float_identifiers(node, identifiers)
    if floats:
        raise UnsupportedSchemaSemanticsError(float_identifiers_reason(node.kind, floats))


def _relationship_field(relationship: NormalizedRelationship) -> tuple[Any, Any]:
    """Return the annotation and default the generator would render for a relationship."""
    if relationship.cardinality == "one":
        return (str | None, None) if relationship.optional else (str, _REQUIRED)
    return (list[str] | None, []) if relationship.optional else (list[str], [])


def _intermediate_base(model_base: type[DiffSyncModel]) -> type[DiffSyncModel]:
    """Build the generated file's ``_GeneratedModelBase`` over a resolved model base."""
    declared = getattr(model_base, "model_fields", {})
    annotations: dict[str, Any] = {}
    namespace: dict[str, Any] = {}
    if "local_id" not in declared:
        annotations["local_id"] = str | None
        namespace["local_id"] = None
    if "local_data" not in declared:
        annotations["local_data"] = Any | None
        namespace["local_data"] = None
    namespace["__annotations__"] = annotations
    return cast("type[DiffSyncModel]", type("_GeneratedModelBase", (model_base,), namespace))


def build_runtime_models(
    *,
    snapshot: DestinationSchemaSnapshot,
    configuration: SyncConfig,
    model_base: type[DiffSyncModel],
) -> dict[str, type[DiffSyncModel]]:
    """Build one side's fresh ``{kind: model class}`` mapping for one run.

    Every call returns new class objects over a new intermediate base, so two
    configurations sharing a kind name — or a rebuild after a schema change — cannot
    reach each other's classes. Nothing is cached, registered, or written.

    Raises:
        UnsupportedSchemaSemanticsError: a mapped attribute declares a kind outside
            :data:`ATTRIBUTE_TYPE_DOMAIN`, a ``Float`` attribute declares a default that is
            not a finite number, or a ``Float`` attribute is one of a kind's identifiers.
    """
    intermediate = _intermediate_base(model_base)
    models: dict[str, type[DiffSyncModel]] = {}
    for kind, node in sorted(snapshot.kinds.items()):
        # The generator helpers read a node's kind, attributes and relationships, which
        # the normalized kind presents under the same names.
        view = cast("NodeSchema", node)
        identifiers = get_identifiers(node=view, config=configuration)
        if not identifiers or not has_node(config=configuration, name=kind):
            continue
        _refuse_float_identifiers(node, identifiers)
        annotations: dict[str, Any] = {}
        namespace: dict[str, Any] = {
            "_modelname": kind,
            "_identifiers": tuple(identifiers),
            "_attributes": tuple(sorted(get_attributes(node=view, config=configuration) or ())),
        }
        for member in (*node.attributes, *node.relationships):
            if not has_field(config=configuration, name=kind, field=member.name):
                continue
            annotation, default = (
                _attribute_field(member, kind=kind)
                if isinstance(member, NormalizedAttribute)
                else _relationship_field(member)
            )
            annotations[member.name] = annotation
            if default is not _REQUIRED:
                namespace[member.name] = default
        namespace["__annotations__"] = annotations
        models[kind] = cast("type[DiffSyncModel]", type(kind, (intermediate,), namespace))
    return models


def mapped_attribute_kinds(snapshot: DestinationSchemaSnapshot, configuration: SyncConfig) -> set[str]:
    """Return every attribute kind the configuration maps on a declared kind."""
    return {
        attribute.kind
        for node in snapshot.kinds.values()
        for attribute in node.attributes
        if has_field(config=configuration, name=node.kind, field=attribute.name)
    }


__all__ = [
    "ATTRIBUTE_TYPE_DOMAIN",
    "FLOAT_VALUE",
    "NON_INFRAHUB_ATTRIBUTE_KINDS",
    "NormalizedKind",
    "build_runtime_models",
    "float_identifiers",
    "float_identifiers_reason",
    "mapped_attribute_kinds",
]
