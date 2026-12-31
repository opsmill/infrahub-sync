"""AR1/AR5/AR9: a registered NetBox to Infrahub run executes on runtime models.

The engine, both adapters, extraction, the diff and the saved plan are the product's
own; only the two provider clients are faked, so this exercises the seam a real run uses
rather than a mock standing in for it. No generated Python exists anywhere on the path,
and no network call is possible.
"""

from __future__ import annotations

import copy
import importlib
import json
import logging
import re
import sys
import types
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from infrahub_sdk import InfrahubClientSync
from infrahub_sdk.exceptions import NodeNotFoundError

from infrahub_sync.adapter_files.loading import AdapterLoadSettings, load_registered_adapter, release_loaded_adapters
from infrahub_sync.configuration import SyncConfiguration, parse_sync_configuration
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.configuration.runtime import resolve_runtime_instance
from infrahub_sync.execution import execute_run
from infrahub_sync.infrahub_relationship_input import RELATIONSHIP_INPUT_QUERY
from infrahub_sync.plan.review import SavedPlan
from infrahub_sync.product_store import ProductRun, local_product_projection
from infrahub_sync.product_store.adapter_versions import declarations_of_configuration
from infrahub_sync.runtime_schema import RegisteredSourceClasses, build_runtime_model_plan
from infrahub_sync.runtime_schema import worker as worker_module
from infrahub_sync.utils import PlanApplier, get_potenda_from_instance
from tests.configuration.validation_configurations import DESTINATION_CREDENTIAL, credential_configuration_data
from tests.helpers.infrahub_graphql import relationship_input_answer
from tests.helpers.stored_credentials import create_stored_credential_names
from tests.product_store.sample_adapters import ADMIN, SAMPLE, install_adapter_file, recover_sample_directory
from tests.runtime_schema.override_refusals import (
    assert_registration_refuses_the_override,
    assert_run_start_refuses_the_override,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub_sync import SyncInstance

# NetBox is only the example source here; the loading step is not under test (tests/conftest.py).
pytestmark = pytest.mark.usefixtures("netbox_runs_without_adapter_row")

TAG_ATTRIBUTES = {
    "name": {"kind": "Text", "optional": False, "default_value": None, "unique": True},
    "description": {"kind": "Text", "optional": True, "default_value": None, "unique": False},
}
# The fields that the Sync API released to the run for each block of the sync configuration.
RELEASED = {"source": {"token": "netbox-execution-canary"}, "destination": {"token": "infrahub-execution-canary"}}
SNAPSHOT: dict[str, Any] = {
    "BuiltinTag": {
        "human_friendly_id": ["name__value"],
        "uniqueness_constraints": [["name__value"]],
        "attributes": TAG_ATTRIBUTES,
        "relationships": {},
    },
}
MAPPING = [
    {
        "name": "BuiltinTag",
        "mapping": "extras.tags",
        "fields": [{"name": "name", "mapping": "name"}, {"name": "description", "mapping": "description"}],
    }
]
# One NetBox tag the destination does not have, and one whose description differs.
NETBOX_TAGS = [
    {"id": 1, "name": "blue", "description": "cool"},
    {"id": 2, "name": "green", "description": "fresh"},
]
INFRAHUB_TAGS = [{"id": "node-green", "name": "green", "description": "stale"}]


# --- narrow provider fakes --------------------------------------------------------------


@dataclass
class _Attribute:
    value: Any


@dataclass
class _NodeSchema:
    kind: str
    attribute_names: list[str] = field(default_factory=list)
    relationships: list[Any] = field(default_factory=list)
    relationship_names: list[str] = field(default_factory=list)
    human_friendly_id: list[str] = field(default_factory=lambda: ["name__value"])
    uniqueness_constraints: list[list[str]] = field(default_factory=lambda: [["name__value"]])


class _Node:
    """One destination node, in the shape the adapter reads."""

    def __init__(self, node_id: str, kind: str, attributes: dict[str, Any], branch: str = "main") -> None:
        self.id = node_id
        self.branch = branch
        self._schema = _NodeSchema(kind=kind, attribute_names=list(attributes))
        for name, value in attributes.items():
            setattr(self, name, _Attribute(value=value))

    def get_kind(self) -> str:
        return self._schema.kind

    def get_branch(self) -> str:
        return self.branch


class _Store:
    def __init__(self) -> None:
        self.nodes: dict[str, _Node] = {}

    def set(self, key: str, node: _Node) -> None:
        self.nodes[key] = node

    def get(self, key: str, **_kwargs: object) -> _Node | None:
        return self.nodes.get(key)


class _SchemaEndpoint:
    def __init__(self, schema: dict[str, Any]) -> None:
        self._schema = schema
        self.branches: list[str | None] = []

    def all(self, branch: str | None = None) -> dict[str, Any]:
        self.branches.append(branch)
        return self._schema


class _InfrahubClient:
    """The Infrahub SDK surface the destination adapter uses, and nothing else."""

    # The SDK settings a full read sets for the length of the call.
    pagination_size = 50
    max_concurrent_execution = 1

    def __init__(self, address: str, config: object) -> None:
        self.address = address
        self.config = config
        self.schema = _SchemaEndpoint(
            {
                kind: _NodeSchema(kind=kind, attribute_names=list(definition["attributes"]))
                for kind, definition in SNAPSHOT.items()
            }
        )
        self.store = _Store()
        self.created: list[tuple[str, dict[str, Any]]] = []

    @staticmethod
    def execute_graphql(*, query: str) -> dict[str, Any]:
        """The relationship form of Infrahub 1.12, or the import account behind the token, by the query.

        Only the arguments infrahub-sdk 1.18 accepts: `operation_name` arrived in 1.22.
        """
        if query == RELATIONSHIP_INPUT_QUERY:
            return relationship_input_answer("1.12")
        assert "AccountProfile" in query, f"unexpected GraphQL query {query!r}"
        return {"AccountProfile": {"id": "import-account-id", "name": {"value": "import-account"}}}

    @staticmethod
    def get_version() -> str:
        """A server older than 1.7.0, so the plan reads no `updated_by` or `updated_at` from these nodes."""
        return "1.6.0"

    @staticmethod
    def get(*_args: object, **kwargs: object) -> _Node:
        raise NodeNotFoundError(identifier={"key": [str(kwargs)]}, node_type=str(kwargs.get("kind")))

    @staticmethod
    def all(kind: str, **_kwargs: object) -> list[_Node]:
        if kind != "BuiltinTag":
            return []
        return [
            _Node(tag["id"], kind, {"name": tag["name"], "description": tag["description"]}) for tag in INFRAHUB_TAGS
        ]


class _NetboxEndpoint:
    def __init__(self, records: list[dict[str, Any]]) -> None:
        self._records = records

    def all(self) -> list[dict[str, Any]]:
        return [dict(record) for record in self._records]


def _forget_netbox_adapter() -> None:
    """Drop the NetBox adapter of its project so the next import binds the current pynetbox stub.

    Only NetBox needs this: it imports its driver at module load, so a module another
    suite imported against a different stub keeps that stub. The Infrahub adapter's
    client is patched by attribute on the live module, which needs no reimport.
    """
    for name in [name for name in sys.modules if name.split(".")[0] == "infrahub_sync_netbox"]:
        del sys.modules[name]


@pytest.fixture(name="providers", autouse=True)
def _providers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[dict[str, Any]]:
    """Install both provider clients and the run cache; nothing may reach a network."""
    clients: dict[str, Any] = {}

    def _netbox_api(url: str, token: str) -> types.SimpleNamespace:
        del url, token
        api = types.SimpleNamespace(extras=types.SimpleNamespace(tags=_NetboxEndpoint(NETBOX_TAGS)))
        clients["netbox"] = api
        return api

    def _infrahub_client(address: str, config: object) -> _InfrahubClient:
        client = _InfrahubClient(address, config)
        clients["infrahub"] = client
        return client

    driver = cast("Any", types.ModuleType("pynetbox"))
    driver.api = _netbox_api
    monkeypatch.setitem(sys.modules, "pynetbox", driver)
    _forget_netbox_adapter()
    monkeypatch.setattr("infrahub_sync.adapters.infrahub.InfrahubClientSync", _infrahub_client)
    schema_branches: list[str] = []

    def _read_schema(_configuration: SyncConfiguration, branch: str, **_declarations: object) -> dict[str, Any]:
        schema_branches.append(branch)
        return SNAPSHOT

    clients["schema_branches"] = schema_branches
    monkeypatch.setattr(worker_module, "read_destination_schema_snapshot", _read_schema)
    monkeypatch.setenv("INFRAHUB_SYNC_CACHE_DIR", str(tmp_path / "runs"))
    yield clients
    _forget_netbox_adapter()


def _registered_instance(
    tmp_path: Path,
    *,
    branch: str | None = None,
    run_branch: str | None = None,
    source_adapter: str | None = None,
) -> SyncInstance:
    """One registered sync configuration resolved and prepared exactly as the worker prepares it."""
    content = credential_configuration_data()
    content["configuration"]["schema_mapping"] = MAPPING
    if branch is not None:
        content["configuration"]["destination"]["settings"]["branch"] = branch
    if source_adapter is not None:
        content["configuration"]["source"]["adapter"] = source_adapter
    sync_configuration: SyncConfiguration = parse_sync_configuration(content)
    instance = resolve_runtime_instance(
        sync_configuration, directory=str(tmp_path / "config"), released=RELEASED, declarations=PACKAGED_DECLARATIONS
    )
    (tmp_path / "config").mkdir(exist_ok=True)
    instance._runtime_models = build_runtime_model_plan(
        sync_configuration=sync_configuration,
        instance=instance,
        run_branch=run_branch,
        scope="both",
        declarations=PACKAGED_DECLARATIONS,
    )
    return instance


# --- AR1: a registered run plans creates and updates on runtime models -------------------


def test_a_registered_run_plans_creates_and_updates_through_engine_assembly(tmp_path: Path) -> None:
    instance = _registered_instance(tmp_path)

    saved = execute_run(
        instance,
        operation="plan",
        run_id="registered-execution",
        print_diff=False,
        _return_saved_plan=True,
    )

    assert isinstance(saved, SavedPlan)
    summary = saved.summary()
    assert summary.by_action == {"create": 1, "update": 1}
    assert summary.by_kind == {"BuiltinTag": 2}
    actions = {(operation.action, operation.kind) for operation in saved.operations()}
    assert actions == {("create", "BuiltinTag"), ("update", "BuiltinTag")}


def test_the_run_binds_runtime_models_onto_both_installed_adapters(tmp_path: Path) -> None:
    instance = _registered_instance(tmp_path)
    plan = instance._runtime_models
    assert plan is not None
    assert plan.source is not None

    engine = get_potenda_from_instance(sync_instance=instance, run_id="registered-binding")

    live = importlib.import_module("infrahub_sync.adapters.infrahub")
    source = cast("Any", engine.source)
    destination = cast("Any", engine.destination)
    # Installed resolution reached execution: these are the classes the plan resolved.
    assert type(source) is plan.source.adapter_class
    assert type(destination) is plan.destination.adapter_class
    assert isinstance(destination, live.InfrahubAdapter)
    # And the classes each adapter loads with are this run's, over that side's base.
    assert source.BuiltinTag is plan.source.models["BuiltinTag"]
    assert destination.BuiltinTag is plan.destination.models["BuiltinTag"]
    assert issubclass(destination.BuiltinTag, live.InfrahubModel)


def test_registered_engine_and_saved_plan_apply_use_snapshot_generic_peers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = copy.deepcopy(SNAPSHOT)
    snapshot["LocationSite"] = {
        "human_friendly_id": ["name__value"],
        "uniqueness_constraints": [["name__value"]],
        "attributes": {"name": TAG_ATTRIBUTES["name"]},
        "relationships": {},
    }
    snapshot["InfraDevice"] = {
        "human_friendly_id": ["name__value"],
        "uniqueness_constraints": [["name__value"]],
        "attributes": {"name": TAG_ATTRIBUTES["name"]},
        "relationships": {
            "site": {"peer": "LocationHosting", "cardinality": "one", "optional": True, "kind": "Generic"}
        },
    }
    snapshot["LocationHosting"] = {
        "used_by": ["LocationSite", "UnmappedKind"],
        "human_friendly_id": [],
        "uniqueness_constraints": [],
        "attributes": {},
        "relationships": {},
    }
    monkeypatch.setattr(
        worker_module, "read_destination_schema_snapshot", lambda _configuration, _branch, **_declarations: snapshot
    )
    content = credential_configuration_data()
    content["configuration"]["schema_mapping"] = [
        {"name": "LocationSite", "mapping": "dcim.sites", "fields": [{"name": "name", "mapping": "name"}]},
        {
            "name": "InfraDevice",
            "mapping": "dcim.devices",
            "fields": [
                {"name": "name", "mapping": "name"},
                {"name": "site", "mapping": "site", "reference": "LocationHosting"},
            ],
        },
    ]
    sync_configuration = parse_sync_configuration(content)
    instance = resolve_runtime_instance(
        sync_configuration, directory=str(tmp_path / "config"), released=RELEASED, declarations=PACKAGED_DECLARATIONS
    )
    (tmp_path / "config").mkdir()
    instance._runtime_models = build_runtime_model_plan(
        sync_configuration=sync_configuration,
        instance=instance,
        run_branch=None,
        scope="both",
        declarations=PACKAGED_DECLARATIONS,
    )
    assert instance._runtime_models.generic_peers == {"LocationHosting": ("LocationSite", "UnmappedKind")}

    engine = get_potenda_from_instance(sync_instance=instance, run_id="generic-engine")
    assert engine.top_level == ["LocationSite", "InfraDevice"]
    assert engine.tiers == [{"LocationSite"}, {"InfraDevice"}]

    instance._runtime_models = build_runtime_model_plan(
        sync_configuration=sync_configuration,
        instance=instance,
        run_branch=None,
        scope="destination",
        declarations=PACKAGED_DECLARATIONS,
    )
    applier = PlanApplier.open_existing(instance, run_id="generic-engine")
    assert applier.engine.top_level == ["LocationSite", "InfraDevice"]
    assert applier.engine.tiers == [{"LocationSite"}, {"InfraDevice"}]


def _tier_layout_messages(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    """The tier-layout lines (`tier N (size): [...]`) captured at exactly `level`."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.levelno == level and re.search(r"\btier \d+ \(", record.getMessage())
    ]


def test_planning_logs_each_tier_of_the_write_order_once(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    instance = _registered_instance(tmp_path)
    caplog.set_level(logging.DEBUG, logger="infrahub_sync")

    get_potenda_from_instance(sync_instance=instance, run_id="tier-log-plan")

    assert _tier_layout_messages(caplog, logging.INFO) == ["tier 0 (1): ['BuiltinTag']"]


def test_opening_a_run_for_apply_does_not_announce_the_write_order_again(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Opening the run for apply recomputes the layout whether or not a plan is stored.
    instance = _registered_instance(tmp_path)
    get_potenda_from_instance(sync_instance=instance, run_id="tier-log-apply")
    caplog.clear()
    caplog.set_level(logging.DEBUG, logger="infrahub_sync")

    applier = PlanApplier.open_existing(instance, run_id="tier-log-apply")

    assert applier.engine.tiers == [{"BuiltinTag"}]
    assert _tier_layout_messages(caplog, logging.INFO) == []
    assert _tier_layout_messages(caplog, logging.DEBUG) == ["tier 0 (1): ['BuiltinTag']"]


def test_no_generated_python_is_written_or_read_by_a_registered_run(tmp_path: Path) -> None:
    instance = _registered_instance(tmp_path)
    # Scoped to this run: the legacy path legitimately imports generated wrappers, and
    # other suites leave those modules behind.
    before = {name for name in sys.modules if name.endswith(".adapter")}

    execute_run(
        instance,
        operation="plan",
        run_id="registered-no-generated-files",
        print_diff=False,
    )

    assert list((tmp_path / "config").rglob("*.py")) == []
    assert {name for name in sys.modules if name.endswith(".adapter")} == before


# --- AR5: the constructed destination works against the effective branch -----------------


@pytest.mark.parametrize(
    "case",
    [
        ("staging", None, None, False, "staging"),
        (None, "review", None, False, "review"),
        ("staging", "review", None, False, "staging"),
        (None, None, None, False, "main"),
        (None, None, "ambient", False, "main"),
        (None, None, None, True, "main"),
        (None, None, "ambient", True, "main"),
        ("staging", None, None, True, "staging"),
    ],
)
def test_the_constructed_destination_receives_the_effective_branch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    providers: dict[str, Any],
    case: tuple[str | None, str | None, str | None, bool, str],
) -> None:
    declared, run_branch, ambient_branch, from_git, expected = case
    monkeypatch.delenv("INFRAHUB_DEFAULT_BRANCH", raising=False)
    if ambient_branch is not None:
        monkeypatch.setenv("INFRAHUB_DEFAULT_BRANCH", ambient_branch)
    monkeypatch.setenv("INFRAHUB_DEFAULT_BRANCH_FROM_GIT", str(from_git).lower())
    monkeypatch.setenv("INFRAHUB_ADDRESS", "invalid-ambient-address")
    instance = _registered_instance(tmp_path, branch=declared, run_branch=run_branch)
    plan = instance._runtime_models
    assert plan is not None

    engine = get_potenda_from_instance(sync_instance=instance, branch=run_branch, run_id="registered-branch")

    destination = cast("Any", engine.destination)
    assert plan.branch == expected
    assert providers["schema_branches"] == [expected]
    assert destination.destination_binding.branch == expected
    assert destination.client.config.default_branch == expected
    assert destination.client.config.default_branch_from_git is False
    assert destination.client.config.default_infrahub_branch == expected
    assert destination.client.config.address == destination.destination_binding.url
    sdk_client = InfrahubClientSync(address=destination.destination_binding.url, config=destination.client.config)
    assert sdk_client.default_branch == destination.destination_binding.branch
    assert destination.client.schema.branches == [expected]
    client_branches: list[str | None] = []

    def _capture_client_branch(*, branch: str | None, **_kwargs: object) -> None:
        client_branches.append(branch)
        raise LookupError

    monkeypatch.setattr(sdk_client.schema, "get", _capture_client_branch)
    with pytest.raises(LookupError):
        sdk_client.get(kind="CoreAccount", name__value="source")
    with pytest.raises(LookupError):
        sdk_client.create(kind="CoreAccount", data={"name": "source"})
    assert client_branches == [expected, expected]


# --- Spec 031: the class the engine runs is the class of the registered adapter file ---------
#
# Earlier releases let a registered sync configuration name an installed class in `source.adapter`: a
# dotted module, a namespace distribution or an entry point, with an optional `:ClassName`.
# A run now loads the adapter file that is registered for its configuration, and a sync configuration
# that sets `source.adapter` is refused.


def test_the_classes_of_a_registered_adapter_file_reach_engine_assembly(
    tmp_path: Path, sample_adapter_files: dict[str, Path]
) -> None:
    """The adapter class and the model base that `entry` names are the ones the engine constructs with."""
    records = tmp_path / "records.json"
    records.write_text(json.dumps({"extras.tags": NETBOX_TAGS}), encoding="utf-8")
    projection = local_product_projection(tmp_path / "store")
    row = install_adapter_file(projection, sample_adapter_files["1.0.0"]).version
    assert row is not None
    create_stored_credential_names(projection, DESTINATION_CREDENTIAL)
    content = credential_configuration_data("sample-prod")
    content["configuration"]["source"] = {"name": SAMPLE, "settings": {"records_path": str(records)}}
    content["configuration"]["schema_mapping"] = MAPPING
    sync_configuration: SyncConfiguration = parse_sync_configuration(content)
    version = projection.create_configuration(sync_configuration, registered_by=ADMIN)
    projection.create_run(
        ProductRun(
            run_id="registered-file",
            operation="plan",
            configuration_reference=f"{version.config_id}@1",
            actor=ADMIN,
            started_at=datetime(2026, 11, 25, 9, 0, tzinfo=UTC),
            phase="accepted",
        )
    )
    (tmp_path / "scratch").mkdir()
    try:
        loaded = load_registered_adapter(
            projection,
            run_id="registered-file",
            config_id=version.config_id,
            registry_version=version.registry_version,
            sync_configuration=sync_configuration,
            scratch=tmp_path / "scratch",
            settings=AdapterLoadSettings(install=recover_sample_directory),
        )
        assert loaded is not None
        declarations = declarations_of_configuration(
            projection, SAMPLE, run_id="registered-file", fallback=PACKAGED_DECLARATIONS
        )
        instance = resolve_runtime_instance(
            sync_configuration,
            directory=str(tmp_path / "config"),
            released={"destination": RELEASED["destination"]},
            declarations=declarations,
        )
        instance._runtime_models = build_runtime_model_plan(
            sync_configuration=sync_configuration,
            instance=instance,
            run_branch=None,
            scope="both",
            declarations=declarations,
            registered_source=RegisteredSourceClasses(adapter_class=loaded.adapter_class, model_base=loaded.model_base),
        )

        engine = get_potenda_from_instance(sync_instance=instance, run_id="registered-file")

        plan = instance._runtime_models
        assert plan is not None
        assert plan.source is not None
        assert (loaded.version, loaded.sha256) == ("1.0.0", row.sha256)
        assert type(engine.source) is loaded.adapter_class
        origin = sys.modules[loaded.adapter_class.__module__].__file__
        assert origin is not None
        assert Path(origin).resolve().is_relative_to(loaded.directory)
        assert issubclass(plan.source.models["BuiltinTag"], loaded.model_base)
        assert cast("Any", engine.source).BuiltinTag is plan.source.models["BuiltinTag"]
        # The destination class of such a run is the Infrahub adapter of Sync, imported by name.
        live = importlib.import_module("infrahub_sync.adapters.infrahub")
        assert type(engine.destination) is live.InfrahubAdapter
    finally:
        release_loaded_adapters()


@pytest.mark.parametrize(
    "source_adapter",
    [
        pytest.param("plugin_source:PluginAdapter", id="entry-point-and-class"),
        pytest.param("plugin_source:MissingAdapter", id="entry-point-and-a-class-it-does-not-provide"),
        pytest.param("vendor_ns.sync_plugins.adapter", id="namespace-distribution"),
    ],
)
def test_a_configuration_that_names_an_installed_source_class_is_refused(tmp_path: Path, source_adapter: str) -> None:
    """The three installed-source cases of earlier releases: none reaches engine assembly (FR-024a)."""
    content = credential_configuration_data()
    content["configuration"]["schema_mapping"] = MAPPING
    content["configuration"]["source"]["adapter"] = source_adapter
    sync_configuration: SyncConfiguration = parse_sync_configuration(content)

    assert_registration_refuses_the_override(sync_configuration)
    assert_run_start_refuses_the_override(sync_configuration, tmp_path)


# --- The Infrahub plan stays the same when a destination adapter can be installed (spec 031, T280) ---

# Captured at d0345363c, before the loading of an installed destination adapter (T281). The version
# of the destination adapter is recorded in `run_adapter_uses`, outside the plan, so neither value
# may change (spec 036, FR-015).
#
# The plan checksum changed once on purpose, on 2026-12-09 (product owner decision, item 7 of the
# live run of spec 036): every plan records in `plan/last_changes.jsonl` the value the destination
# held for each changed field. The one record of this plan, field `description`, gained
# `"destination_held": {"value": "stale"}`, so the file's digest, and through the manifest the
# checksum, changed from 62c621d9ba4f21ff997d11291145af419d340c4505f77e72fef08013e1ba7794. The
# operations and the schema fingerprint are unchanged.
PINNED_INFRAHUB_PLAN_CHECKSUM = "71e7847460a89a3337a037cf08c1c013539aab267f0268fc7a9820b4573066b1"
PINNED_INFRAHUB_SCHEMA_FINGERPRINT = "09b5a795ed013befbe1e17405989160b76bc2c6222683f862441c74df087ac09"


def test_the_checksum_and_the_schema_fingerprint_of_an_infrahub_plan_do_not_change(tmp_path: Path) -> None:
    instance = _registered_instance(tmp_path)

    saved = execute_run(
        instance, operation="plan", run_id="pinned-infrahub-plan", print_diff=False, _return_saved_plan=True
    )

    assert isinstance(saved, SavedPlan)
    assert saved.manifest.schema_fingerprint == PINNED_INFRAHUB_SCHEMA_FINGERPRINT
    assert saved.manifest.plan_checksum == PINNED_INFRAHUB_PLAN_CHECKSUM
