"""Registered composition's runtime model plan: one schema read, one set of classes.

A registered run reads the destination schema once, through the destination adapter's
own declared capability, and derives everything it needs from that one immutable value:
both sides' model classes and the plan's schema fingerprint. There is no second read to
disagree with the first, and no generated Python on the path.

The admitted profile is an Infrahub destination — it owns both V3 seams, schema
discovery and saved-plan writes. A sync configuration outside it refuses here, before any schema
I/O. The source is the adapter that the run loaded from its registered adapter file, or the
Infrahub adapter of the Sync package. The destination is the Infrahub adapter of the Sync package,
or the destination adapter version that the run loaded (spec 031, T281). No class of a run is
resolved through the plugin loader (spec 031, T073).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import import_module
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Literal

from infrahub_sync.configuration.capabilities import (
    DestinationSchemaReadError,
    destination_token,
    get_adapter_capabilities,
)
from infrahub_sync.configuration.capabilities import (
    UnknownAdapterCapabilitiesError as _UnknownAdapterCapabilitiesError,
)
from infrahub_sync.configuration.runtime import destination_branch, effective_destination_branch
from infrahub_sync.plan.keying import writable_convergence_reason

from .domain import normalize_destination_schema
from .errors import (
    DestinationBranchNotFoundError,
    DestinationSchemaUnavailableError,
    ExternalDestinationSchemaUnavailableError,
    MissingMappedKindError,
    UnsupportedDestinationProfileError,
    UnsupportedSourceAdapterError,
    UnwritableConvergenceIdentityError,
)
from .models import build_runtime_models
from .projection import compute_consumed_schema_fingerprint

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from diffsync import DiffSyncModel

    from infrahub_sync import SyncAdapter, SyncConfig, SyncInstance
    from infrahub_sync.adapter_files.declaration import AdapterDeclaration
    from infrahub_sync.configuration.capabilities import DeclarationSource
    from infrahub_sync.configuration.models import SyncConfiguration

    from .domain import DestinationSchemaSnapshot


# What one stage's runtime preparation must produce. A saved-plan apply constructs the
# destination only, so building — and therefore resolving — the source would reintroduce
# the source dependency a no-source apply exists to avoid.
RuntimeModelScope = Literal["destination", "both"]
STAGE_RUNTIME_MODEL_SCOPE: Mapping[str, RuntimeModelScope | None] = MappingProxyType(
    {"plan": "both", "sync": "both", "apply": "destination", "resume": "destination", "verify": None}
)


# The destination of every run, and the source of a run whose source names it: the Infrahub
# adapter of the Sync package, imported by its module and class names (spec 031, research R10).
# An entry point is never read for it, because entry points are read from every directory on the
# import path, and that path holds the directory of an adapter file.
REGISTERED_DESTINATION_NAME: Final = "infrahub"
_REGISTERED_DESTINATION_MODULE: Final = "infrahub_sync.adapters.infrahub"
_REGISTERED_DESTINATION_ADAPTER: Final = "InfrahubAdapter"
_REGISTERED_DESTINATION_MODEL: Final = "InfrahubModel"
# The source adapters of the Sync package, by name: the module, the adapter class and the model base.
# Only the Infrahub adapter is part of Sync (spec 031, T282).
_SYNC_SOURCE_CLASSES: Final[Mapping[str, tuple[str, str, str]]] = MappingProxyType(
    {
        REGISTERED_DESTINATION_NAME: (
            _REGISTERED_DESTINATION_MODULE,
            _REGISTERED_DESTINATION_ADAPTER,
            _REGISTERED_DESTINATION_MODEL,
        ),
    }
)


@dataclass(frozen=True, slots=True)
class RegisteredSourceClasses:
    """The two classes that a run loaded from the registered adapter file of its source.

    ``adapter_class`` and ``model_base`` are the classes that the field ``entry`` of the
    declaration names. The process of the run imported them from the unpacked file
    (``infrahub_sync.adapter_files.loading``).
    """

    adapter_class: type[Any]
    model_base: type[Any]


# The class method a destination adapter outside Sync reads its schema with (spec 036, FR-003).
DESTINATION_SCHEMA_READ_METHOD: Final = "read_destination_schema"


@dataclass(frozen=True, slots=True)
class RegisteredDestinationClasses:
    """The classes and the declaration of a destination adapter outside the Sync package.

    ``adapter_class`` and ``model_base`` are the classes that the field ``entry`` of
    ``declaration`` names. The process of the run imported them from the directory of the
    destination adapter version that it loaded (``infrahub_sync.adapter_files.loading``, spec 031
    T281). The run reads the destination schema through the class method
    ``read_destination_schema`` of ``adapter_class`` (spec 036, FR-003, FR-008).
    """

    adapter_class: type[Any]
    model_base: type[Any]
    declaration: AdapterDeclaration


@dataclass(frozen=True, slots=True)
class RuntimeSideModels:
    """One side's resolved adapter class and its fresh model classes."""

    adapter_class: type[Any]
    models: Mapping[str, type[DiffSyncModel]]


@dataclass(frozen=True, slots=True)
class RuntimeModelPlan:
    """One run's resolved sides and the schema identity they were built from.

    ``source`` is ``None`` on a destination-only plan. Both sides, when present, come
    from the one snapshot this plan's ``schema_fingerprint`` was computed over.

    ``branch`` is ``None`` for a destination without branches. ``registered_destination_snapshot``
    is that snapshot when the run's destination is outside the Sync package
    (``registered_destination``), and ``None`` for the Infrahub destination, whose plan keeps
    reading the schema of its adapter (spec 036, FR-016).
    """

    branch: str | None
    schema_fingerprint: str
    destination: RuntimeSideModels
    source: RuntimeSideModels | None
    generic_peers: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    # The choices of each mapped Dropdown attribute, by kind and attribute name, from the same
    # snapshot (spec 007 research R4). The plan checks each mapped value against them.
    dropdown_choices: Mapping[str, Mapping[str, tuple[str, ...]]] = field(default_factory=dict)
    registered_destination_snapshot: DestinationSchemaSnapshot | None = None


def registered_destination_snapshot(configuration: Any) -> DestinationSchemaSnapshot | None:
    """The destination schema snapshot of a run whose destination is outside Sync, or `None`.

    `None` for a run without a runtime model plan and for an Infrahub run.
    """
    plan = getattr(configuration, "_runtime_models", None)
    if not isinstance(plan, RuntimeModelPlan):
        return None
    return plan.registered_destination_snapshot


def mapped_dropdown_choices(
    snapshot: DestinationSchemaSnapshot, configuration: SyncConfig
) -> dict[str, dict[str, tuple[str, ...]]]:
    """Return the choices of every Dropdown attribute the configuration maps, by kind and attribute."""
    found: dict[str, dict[str, tuple[str, ...]]] = {}
    for mapping in configuration.schema_mapping:
        node = snapshot.kinds.get(mapping.name)
        if node is None:
            continue
        mapped = {field.name for field in mapping.fields or ()}
        for attribute in node.attributes:
            if attribute.choices is not None and attribute.name in mapped:
                found.setdefault(mapping.name, {})[attribute.name] = attribute.choices
    return found


def planned_dropdown_choices(configuration: Any) -> Mapping[str, Mapping[str, tuple[str, ...]]] | None:
    """The Dropdown choices of a run's runtime model plan, or `None` when the run has none.

    A run without a runtime model plan has no destination schema snapshot, so its plan cannot
    check Dropdown values (spec 007 research R4). The direct Prefect flow started such runs
    until it was retired; no route of a deployment starts one now.
    """
    plan = getattr(configuration, "_runtime_models", None)
    if not isinstance(plan, RuntimeModelPlan):
        return None
    return plan.dropdown_choices


def read_destination_schema_snapshot(
    sync_configuration: SyncConfiguration, branch: str, *, declarations: DeclarationSource
) -> Mapping[str, Any]:
    """Read one destination schema snapshot through the declared capability accessor.

    The worker's single schema read, and the only place a registered run performs schema
    I/O. Tests replace this module attribute to inject a snapshot. ``declarations`` gives the
    declaration of the destination adapter.

    Raises:
        UnsupportedDestinationProfileError: the destination declares no schema accessor.
        DestinationSchemaReadError: the accessor's own typed read failure.
    """
    accessor = _require_admitted_destination(sync_configuration.configuration, declarations).destination_schema_accessor
    if accessor is None:  # pragma: no cover - the admission check already refused this
        msg = "destination declares no schema accessor"
        raise UnsupportedDestinationProfileError(msg)
    return accessor(sync_configuration, branch)


def _require_admitted_destination(configuration: SyncConfig, declarations: DeclarationSource) -> Any:
    """Return the destination's declaration, refusing a destination outside the profile."""
    name = configuration.destination.name
    try:
        capabilities = get_adapter_capabilities(name, declarations=declarations)
    except _UnknownAdapterCapabilitiesError:
        msg = (
            f"destination adapter {name!r} is outside the supported runtime-model profile: "
            "it has no configuration capability declaration"
        )
        raise UnsupportedDestinationProfileError(msg) from None
    if not capabilities.destination_schema_validation:
        msg = (
            f"destination adapter {name!r} is outside the supported runtime-model profile: "
            "it does not declare destination schema discovery"
        )
        raise UnsupportedDestinationProfileError(msg)
    return capabilities


def _require_mapped_kinds(configuration: SyncConfig, snapshot_kinds: Mapping[str, Any]) -> None:
    """Refuse a configuration that maps a kind the destination schema does not declare."""
    missing = sorted({mapping.name for mapping in configuration.schema_mapping} - set(snapshot_kinds))
    if missing:
        msg = f"destination schema declares none of the mapped kinds {missing!r}"
        raise MissingMappedKindError(msg)


def _infrahub_classes() -> tuple[type[Any], type[Any]]:
    """Return the adapter class and the model base of the Infrahub adapter of the Sync package."""
    module = import_module(_REGISTERED_DESTINATION_MODULE)
    return getattr(module, _REGISTERED_DESTINATION_ADAPTER), getattr(module, _REGISTERED_DESTINATION_MODEL)


def _destination_classes(
    adapter: SyncAdapter, registered: RegisteredDestinationClasses | None
) -> tuple[type[Any], type[Any]]:
    """Return the classes of the destination.

    For ``infrahub``, the Infrahub adapter of the Sync package, which a run never loads. For any
    other destination, the classes of the destination adapter version that the run loaded
    (``registered``).

    Raises:
        UnsupportedDestinationProfileError: the sync configuration sets ``destination.adapter``; the
            destination is ``infrahub`` and the run was given loaded classes; or the destination
            is another adapter and the run loaded no version of it.
    """
    if adapter.adapter:
        msg = (
            f"destination adapter {adapter.name!r} is outside the supported runtime-model profile: "
            "the sync configuration must not set destination.adapter"
        )
        raise UnsupportedDestinationProfileError(msg)
    if adapter.name == REGISTERED_DESTINATION_NAME:
        if registered is not None:
            msg = "the destination infrahub is part of Sync: a run writes through the Infrahub adapter of Sync"
            raise UnsupportedDestinationProfileError(msg)
        return _infrahub_classes()
    if registered is None or registered.declaration.name != adapter.name:
        msg = (
            f"destination adapter {adapter.name!r} is outside the supported runtime-model profile: "
            "the run loaded no installed version of it"
        )
        raise UnsupportedDestinationProfileError(msg)
    return registered.adapter_class, registered.model_base


_EXTERNAL_READ_FAILED: Final = "the destination adapter could not read the destination schema"


def registered_destination_schema_read(
    adapter: SyncAdapter, registered: RegisteredDestinationClasses
) -> Callable[[SyncConfiguration, str | None], Mapping[str, Any]]:
    """Return the schema read of a destination outside Sync, refusing one the run cannot read.

    A failed read that the returned function raises carries the reason of the adapter and no
    ``detail``: that text comes from an adapter outside Sync.

    Raises:
        UnsupportedDestinationProfileError: the declaration is not the destination's, does not
            state ``destination_schema_read``, or the class has no ``read_destination_schema``
            class method (spec 036, FR-008).
    """
    declaration = registered.declaration
    if declaration.name != adapter.name:
        msg = (
            f"destination adapter {adapter.name!r} is outside the supported runtime-model profile: "
            f"the run was given the declaration of the adapter {declaration.name!r} for it"
        )
        raise UnsupportedDestinationProfileError(msg)
    if not declaration.destination_schema_read:
        msg = (
            f"destination adapter {adapter.name!r} is outside the supported runtime-model profile: "
            "its declaration does not state destination_schema_read"
        )
        raise UnsupportedDestinationProfileError(msg)
    read = getattr(registered.adapter_class, DESTINATION_SCHEMA_READ_METHOD, None)
    if not callable(read):
        msg = (
            f"destination adapter {adapter.name!r} cannot be read: its class "
            f"{registered.adapter_class.__qualname__!r} has no class method {DESTINATION_SCHEMA_READ_METHOD}"
        )
        raise UnsupportedDestinationProfileError(msg)

    def read_without_detail(sync_configuration: SyncConfiguration, branch: str | None) -> Mapping[str, Any]:
        # The `detail` of a failed read is text of an adapter outside Sync: only its short reason
        # reaches a finding or the failure record of a run.
        try:
            return read(sync_configuration, branch)
        except DestinationSchemaReadError as exc:
            if exc.detail is None:
                raise
            raise DestinationSchemaReadError(_EXTERNAL_READ_FAILED, reason=exc.reason) from None

    return read_without_detail


def _source_classes_of_sync(adapter: SyncAdapter) -> tuple[type[Any], type[Any]]:
    """Return the classes of a source adapter that is part of Sync: ``infrahub``.

    Every other source adapter is a registered adapter file, which the run loaded before it builds
    its models (``infrahub_sync.adapter_files.loading``).

    Raises:
        UnsupportedSourceAdapterError: the source is not an adapter of the Sync package, or the
            sync configuration sets ``source.adapter``.
    """
    names = _SYNC_SOURCE_CLASSES.get(adapter.name)
    if names is None or adapter.adapter:
        msg = (
            f"source adapter {adapter.name!r} is not part of Sync, and the run loaded no registered adapter file for it"
        )
        raise UnsupportedSourceAdapterError(msg)
    module_name, adapter_class, model_base = names
    module = import_module(module_name)
    return getattr(module, adapter_class), getattr(module, model_base)


def build_runtime_model_plan(  # pylint: disable=too-many-arguments,too-many-locals
    *,
    sync_configuration: SyncConfiguration,
    instance: SyncInstance,
    run_branch: str | None,
    scope: RuntimeModelScope,
    declarations: DeclarationSource,
    registered_source: RegisteredSourceClasses | None = None,
    registered_destination: RegisteredDestinationClasses | None = None,
) -> RuntimeModelPlan:
    """Build one registered run's adapter classes, model classes, and schema fingerprint.

    ``scope`` is what the stage will construct: ``"both"`` for plan and sync, and
    ``"destination"`` for a saved-plan apply, which builds and resolves nothing for the
    source. Whatever the scope covers comes from one schema read. ``declarations`` gives the
    declaration of the destination adapter.

    ``registered_source`` holds the classes that the run loaded from the registered adapter file
    of its source. Without it, the source must be the Infrahub adapter of the Sync package.
    ``registered_destination`` holds the classes and the declaration that the run loaded for a
    destination adapter outside the Sync package (spec 031, T281). Without it, the destination
    must be the Infrahub adapter of the Sync package, whose schema is read through
    ``read_destination_schema_snapshot``. Both Infrahub classes are imported by their module and
    class names, never through an entry point or the plugin loader (spec 031, research R10).

    With ``registered_destination``, the schema is read through the class method
    ``read_destination_schema`` of its adapter class, with the branch of ``destination_branch``
    (``None`` for a destination without branches), the plan keeps the snapshot, and the Infrahub
    destination classes are not resolved (spec 036).

    Raises:
        UnsupportedDestinationProfileError: the destination is outside the admitted
            profile, or a ``registered_destination`` class has no ``read_destination_schema``;
            raised before any schema I/O.
        DestinationBranchNotFoundError: the destination branch does not exist in Infrahub
            (accessor reason "nobranch").
        DestinationSchemaUnavailableError: the declared accessor could not deliver a
            snapshot. Carries the accessor's short reason and, for a refused token or a
            missing permission, the cause Infrahub states. For a ``registered_destination``,
            the subclass ``ExternalDestinationSchemaUnavailableError``, which names the
            destination adapter and no branch, whatever the reason.
        UnsupportedSchemaSemanticsError: the snapshot, or a mapped attribute's kind, is
            outside the closed schema domain.
        MissingMappedKindError: a plan or sync schema declares no kind for a configured
            mapping. Apply preserves that absence in its live fingerprint so the retained
            plan guard can classify it as schema drift.
        UnsupportedSourceAdapterError: a plan or sync has no ``registered_source`` and its
            source is not the Infrahub adapter; raised before any schema I/O.
    """
    branch: str | None
    if registered_destination is None:
        _require_admitted_destination(instance, declarations)
        destination_class, destination_base = _destination_classes(instance.destination, None)
        infrahub_branch = effective_destination_branch(instance.destination.settings, run_branch)
        branch = infrahub_branch

        def read_schema() -> Mapping[str, Any]:
            return read_destination_schema_snapshot(sync_configuration, infrahub_branch, declarations=declarations)
    else:
        schema_read = registered_destination_schema_read(instance.destination, registered_destination)
        destination_class, destination_base = _destination_classes(instance.destination, registered_destination)
        branch = destination_branch(instance.destination.settings, instance.destination.name, run_branch)

        def read_schema() -> Mapping[str, Any]:
            return schema_read(sync_configuration, branch)

    source_classes: tuple[type[Any], type[Any]] | None = None
    if scope == "both":
        source_classes = (
            _source_classes_of_sync(instance.source)
            if registered_source is None
            else (registered_source.adapter_class, registered_source.model_base)
        )
    try:
        if sync_configuration.configuration.destination.credential is None:
            raw = read_schema()
        else:
            # The destination names a stored credential: the read takes the token that
            # `resolve_runtime_instance` wrote into the instance from the released values.
            released = (instance.destination.settings or {}).get("token")
            with destination_token(released if isinstance(released, str) else None):
                raw = read_schema()
    except DestinationSchemaReadError as exc:
        if registered_destination is not None:
            # A destination outside Sync has no branch (FR-012): the message names the adapter.
            raise ExternalDestinationSchemaUnavailableError(
                adapter=instance.destination.name, reason=exc.reason
            ) from None
        if exc.reason == "nobranch" and branch is not None:
            raise DestinationBranchNotFoundError(branch=branch) from None
        raise DestinationSchemaUnavailableError(reason=exc.reason, branch=branch or "", detail=exc.detail) from None
    snapshot = normalize_destination_schema(raw)
    schema_fingerprint = compute_consumed_schema_fingerprint(configuration=instance, snapshot=snapshot)
    if scope == "both":
        _require_mapped_kinds(instance, snapshot.kinds)
        references = {
            mapping.name: {field.name: field.reference for field in mapping.fields or () if field.reference is not None}
            for mapping in instance.schema_mapping
        }
        for mapping in instance.schema_mapping:
            node = snapshot.kinds[mapping.name]
            mapped_fields = {field.name for field in mapping.fields or ()}
            reason = writable_convergence_reason(
                node=node,
                identity_fields=mapped_fields,
                mapped_fields=mapped_fields,
                schemas=snapshot.kinds,
                references=references,
            )
            if reason:
                msg = f"destination kind {mapping.name!r}: {reason}"
                raise UnwritableConvergenceIdentityError(msg)

    def models(model_base: type[Any]) -> Mapping[str, type[DiffSyncModel]]:
        return build_runtime_models(snapshot=snapshot, configuration=instance, model_base=model_base)

    destination = RuntimeSideModels(adapter_class=destination_class, models=models(destination_base))
    source: RuntimeSideModels | None = None
    if source_classes is not None:
        source_class, source_base = source_classes
        source = RuntimeSideModels(adapter_class=source_class, models=models(source_base))
    return RuntimeModelPlan(
        branch=branch,
        schema_fingerprint=schema_fingerprint,
        destination=destination,
        source=source,
        generic_peers=snapshot.generic_peers,
        dropdown_choices=mapped_dropdown_choices(snapshot, instance),
        registered_destination_snapshot=None if registered_destination is None else snapshot,
    )


def bind_runtime_models(adapter: object, models: Mapping[str, type[DiffSyncModel]]) -> None:
    """Bind one side's model classes onto that run's adapter instance.

    Instance attributes, exactly where the generated ``<Name>Sync`` class declared them,
    so no module, file, process-global registry, or adapter base class is touched and a
    second run cannot reach these classes.
    """
    for kind, model in models.items():
        setattr(adapter, kind, model)
