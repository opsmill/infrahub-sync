"""The generic REST API adapter of the Sync package gives the recorded plan (spec 031, SC-002, FR-076).

The module `infrahub_sync/adapters/genericrestapi.py` and its packaged declaration left the Sync package
with task T065, for the project `adapters/genericrestapi/`, and came back with task T147: the generic
REST API adapter is part of Sync again, next to the Infrahub adapter, as a base that `peeringmanager` and
`webex` subclass (FR-076, constitution 2.2.0 principle III). The values that the module gave before T065
are literal here: the plan rows, the plan fingerprint, the plan problems, the requests and the facts of
the declaration. The module of the Sync package must keep giving them.

Every test reads files of the repository or imports the module of the Sync package, so all of them run
in the unit tier. No adapter file is built: a source that names `genericrestapi` records and loads no
adapter version (FR-022b).
"""

from __future__ import annotations

import importlib
import json
from typing import TYPE_CHECKING, Any

from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncInstance
from infrahub_sync.adapter_files.declaration import RELATIVE_MAPPING_ENDPOINTS
from infrahub_sync.configuration.capabilities import PackagedDeclarationSource
from tests.adapters_parity.harness import (
    ADAPTER_PROJECTS,
    PACKAGED_ADAPTERS,
    REPOSITORY_ROOT,
    RecordedPlan,
    answer_requests,
    declaration_facts,
    plan_fingerprint_of,
)

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from infrahub_sync.adapter_files.declaration import AdapterDeclaration

NAME = "genericrestapi"
# The distribution and the package of the project that T147 removed.
DISTRIBUTION = "infrahub-sync-genericrestapi"
PROJECT_PACKAGE = "infrahub_sync_genericrestapi"
MODULE = f"infrahub_sync.adapters.{NAME}"
# One block for each way of authentication that the declaration names, and the default one.
SETTINGS_BLOCKS: tuple[dict[str, Any], ...] = (
    {},
    {"url": "https://source.invalid", "auth_method": "token", "token": "t"},
    {"url": "https://source.invalid", "auth_method": "x-auth-token", "token": "t"},
    {"url": "https://source.invalid", "auth_method": "api-key", "token": "t"},
    {"url": "https://source.invalid", "auth_method": "key", "token": "t"},
    {"url": "https://source.invalid", "auth_method": "basic", "username": "u", "password": "p"},
    {"url": "https://source.invalid", "auth_method": "none", "verify_ssl": False},
)
ALLOWED_SETTINGS = (
    "api_endpoint",
    "auth_method",
    "password",
    "response_key_pattern",
    "timeout",
    "token",
    "url",
    "username",
    "verify_ssl",
)
EXPECTED_DECLARATION_FACTS: dict[str, Any] = {
    "name": NAME,
    "roles": ("source",),
    "allowed_settings": ALLOWED_SETTINGS,
    "credential_setting_paths": ("token", "username", "password"),
    "incremental_extraction": False,
    "rules": (RELATIVE_MAPPING_ENDPOINTS,),
    "credential_environment_hints": (
        "GENERICRESTAPI_URL",
        "GENERICRESTAPI_TOKEN",
        "GENERICRESTAPI_USERNAME",
        "GENERICRESTAPI_PASSWORD",
    ),
    "request_error_modules": (),
}
"""The facts of `infrahub_sync/adapters/declarations/genericrestapi.adapter.json`, recorded before T065 removed it."""
# The credential fields that `auth_method` selects, and the default method.
EXPECTED_FIELDS_BY_METHOD: dict[str, dict[str, str]] = {
    "token": {"token": "token"},
    "x-auth-token": {"token": "token"},
    "api-key": {"token": "token"},
    "key": {"token": "token"},
    "basic": {"username": "username", "password": "password"},
    "none": {},
}
# One map for each block of `SETTINGS_BLOCKS`: the first block states no method, so it has the default.
EXPECTED_FIELD_MAPS: list[dict[str, str]] = [
    {"token": "token"},
    {"token": "token"},
    {"token": "token"},
    {"token": "token"},
    {"token": "token"},
    {"username": "username", "password": "password"},
    {},
]


def _assert_recorded_facts(declaration: AdapterDeclaration) -> None:
    """The declaration states the facts that the packaged declaration stated."""
    facts = declaration_facts(declaration, SETTINGS_BLOCKS)
    assert {fact: facts[fact] for fact in EXPECTED_DECLARATION_FACTS} == EXPECTED_DECLARATION_FACTS
    assert facts["credential_fields"].fixed == {}
    by_setting = facts["credential_fields"].by_setting
    assert by_setting is not None
    assert (by_setting.setting, by_setting.default) == ("auth_method", "token")
    assert by_setting.values == EXPECTED_FIELDS_BY_METHOD
    assert [dict(field_map.settings) for field_map in facts["credential_field_maps"]] == EXPECTED_FIELD_MAPS
    capabilities = facts["capabilities"]
    assert capabilities.roles == frozenset({"source"})
    assert capabilities.allowed_settings == frozenset(ALLOWED_SETTINGS)
    assert capabilities.credential_setting_paths == ("token", "username", "password")
    assert capabilities.incremental_extraction is False
    assert capabilities.supported_destination_write_operations == frozenset()
    assert capabilities.destination_schema_validation is False


def _packaged_declaration() -> AdapterDeclaration:
    declaration = PackagedDeclarationSource().get(NAME)
    assert declaration is not None
    return declaration


# --- Tests that read the repository ---------------------------------------------------------------


def test_the_sync_package_holds_the_generic_rest_module_and_its_declaration() -> None:
    """The module and the declaration are next to the Infrahub adapter (FR-076); the project is gone (T147)."""
    module = (PACKAGED_ADAPTERS / f"{NAME}.py").read_text(encoding="utf-8")

    assert (PACKAGED_ADAPTERS / f"{NAME}.adapter.json").is_file()
    assert not (PACKAGED_ADAPTERS / "declarations").exists()
    assert not (ADAPTER_PROJECTS / NAME).exists()
    for helper in ("references", "rest_api_client", "utils"):
        assert f"from .{helper} import " in module
        assert (PACKAGED_ADAPTERS / f"{helper}.py").is_file()


def test_the_module_defines_the_two_classes_that_other_projects_subclass() -> None:
    """`peeringmanager` and `webex` subclass both classes; the names and the module must stay."""
    module = (PACKAGED_ADAPTERS / f"{NAME}.py").read_text(encoding="utf-8")

    assert "\nclass GenericrestapiAdapter(" in module
    assert "\nclass GenericrestapiModel(" in module


def test_the_packaged_declaration_states_the_recorded_facts() -> None:
    """Allowed settings, credential settings and fields, incremental extraction, rules, hints, error modules."""
    _assert_recorded_facts(_packaged_declaration())


def test_the_packaged_declaration_names_the_classes_of_the_module() -> None:
    """`entry` names the module of the Sync package; the declaration has no version of its own."""
    declaration = _packaged_declaration()
    entry = getattr(declaration, "entry", None)

    assert entry is not None
    assert entry.adapter == f"{MODULE}:GenericrestapiAdapter"
    assert entry.model == f"{MODULE}:GenericrestapiModel"
    assert not hasattr(declaration, "version")


def test_no_project_names_the_generic_rest_distribution() -> None:
    """Sync and every adapter project name the module of the Sync package, never the removed distribution."""
    texts = {
        "pyproject.toml": (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8"),
        "uv.lock": (REPOSITORY_ROOT / "uv.lock").read_text(encoding="utf-8"),
    }
    for project in sorted(ADAPTER_PROJECTS.glob("*/pyproject.toml")):
        for name in ("pyproject.toml", "uv.lock"):
            path = project.parent / name
            if path.is_file():
                texts[str(path.relative_to(REPOSITORY_ROOT))] = path.read_text(encoding="utf-8")
        for module in sorted(project.parent.rglob("*.py")):
            if ".venv" not in module.parts:
                texts[str(module.relative_to(REPOSITORY_ROOT))] = module.read_text(encoding="utf-8")

    assert [name for name, text in texts.items() if DISTRIBUTION in text or PROJECT_PACKAGE in text] == []


def test_the_module_of_the_sync_package_gives_both_classes() -> None:
    module = importlib.import_module(MODULE)

    assert str(module.__file__) == str((PACKAGED_ADAPTERS / f"{NAME}.py").resolve())
    assert isinstance(module.GenericrestapiAdapter, type)
    assert isinstance(module.GenericrestapiModel, type)


# --- The plan from recorded data (SC-002) --------------------------------------------------------

ORDER = ["BuiltinTag", "LocationSite", "IpamVRF", "DcimDevice", "IpamIPAddress"]
SOURCE_URL = "https://source.invalid"

EXPECTED_FINGERPRINT = "58de325d4637227ef006eaeeb44f22d825afe1e3f2fc32585d70a9022b811379"
"""The plan fingerprint (ADR 0007) of the recorded data, recorded from the module of the Sync package.

The module `infrahub_sync/adapters/genericrestapi.py` gave this value before T065. The module, back in
the Sync package since T147, must keep giving it.
"""

# The columns of a row: action, resource, source_id, dest_id, attribute, old_value, new_value, owner,
# skip_reason, conflict_class.
_ROW_COLUMNS = (
    "action",
    "resource",
    "source_id",
    "dest_id",
    "attribute",
    "old_value",
    "new_value",
    "owner",
    "skip_reason",
    "conflict_class",
)
_EDGE_1 = '{"serial": "SN-31", "site": "paris", "tags": ["core", "edge"], "vendor": "Acme"}'
_EDGE_2 = '{"serial": "", "site": "lyon", "tags": [], "vendor": null}'
_ADDRESS_9 = '{"vrf": "infrahub-sync:not-in-source:IpamVRF:vrf-998"}'
_EXPECTED_ROW_VALUES = (
    ("create", "BuiltinTag", "core", "", "", "", "", "", "", ""),
    ("create", "BuiltinTag", "edge", "", "", "", "", "", "", ""),
    (
        "update",
        "LocationSite",
        "paris",
        "",
        "",
        '{"description": "Old description"}',
        '{"description": "Main site"}',
        "",
        "",
        "",
    ),
    ("create", "LocationSite", "lyon", "", "", "", '{"description": ""}', "", "", ""),
    ("create", "DcimDevice", "edge-1", "", "", "", _EDGE_1, "", "", ""),
    ("create", "DcimDevice", "edge-2", "", "", "", _EDGE_2, "", "", ""),
    ("create", "IpamIPAddress", "10.0.0.1/32", "", "", "", '{"vrf": "default"}', "", "", ""),
    ("create", "IpamIPAddress", "10.0.0.2/32", "", "", "", '{"vrf": null}', "", "", ""),
    ("create", "IpamIPAddress", "10.0.0.9/32", "", "", "", _ADDRESS_9, "", "", ""),
)
EXPECTED_ROWS = tuple(dict(zip(_ROW_COLUMNS, values, strict=True)) for values in _EXPECTED_ROW_VALUES)
"""The rows of the plan of the recorded data, recorded from the module of the Sync package.

`edge-3` names a site that the source does not return, so it has no row. `10.0.0.9/32` names a VRF
that the source does not return, so its row keeps a marker for the peer. The VRF `default` is the
same on both sides and has no row.
"""
EXPECTED_REQUESTS = [
    "/api/v0/tags",
    "/api/v0/sites",
    "/api/v0/vrfs",
    "/api/v0/inventory/devices",
    "/api/v0/ip-addresses",
]
"""The requests in the order the adapter sends them: one read for each element of `ORDER`."""
# The two outcomes of a peer that the source does not return, as the plan report states them: the
# problem of each record, the device that the plan leaves out (required `site`), and the address that
# it keeps without its optional `vrf`. These cases were `tests/adapters/test_peer_not_found_in_source.py`
# of the Sync repository until the module left the Sync package (T065).
EXPECTED_PROBLEMS = [
    ("peer_not_found_in_source", "DcimDevice", "dev-33", "site", "LocationSite", "site-999"),
    ("peer_not_found_in_source", "IpamIPAddress", "ip-83", "vrf", "IpamVRF", "vrf-998"),
]
EXPECTED_LEFT_OUT = [("has_problem", "DcimDevice", "dev-33", ["peer_not_found_in_source"])]
EXPECTED_KEPT = [("peer_not_found_in_source", "IpamIPAddress", {"address": "10.0.0.9/32"}, "vrf", "vrf-998")]


def _report_of(recorded: RecordedPlan) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """The problems, the records left out and the records kept, as `EXPECTED_PROBLEMS` and the others state them."""
    problems = [
        (
            item["problem_type"],
            item["record"]["kind"],
            item["record"]["source_id"],
            item["field"],
            item["peer"]["kind"],
            item["peer"]["source_id"],
        )
        for item in sorted(recorded.problems, key=lambda item: item["record"]["kind"])
    ]
    left_out = [
        (item["cause"], item["record"]["kind"], item["record"]["source_id"], item["problem_types"])
        for item in recorded.left_out
    ]
    kept = [
        (
            item["cause"],
            item["record"]["kind"],
            item["record"]["identity"],
            item["relationship"],
            item["left_out_peer"]["source_id"],
        )
        for item in recorded.kept
    ]
    return problems, left_out, kept


def _destination_schema() -> dict[str, Any]:
    """The destination schema record of the five kinds of the recorded plan."""

    def attribute(kind: str = "Text", *, optional: bool = False) -> dict[str, Any]:
        return {"kind": kind, "optional": optional, "default_value": None, "unique": False, "read_only": False}

    def relationship(peer: str, *, optional: bool, cardinality: str = "one") -> dict[str, Any]:
        return {
            "peer": peer,
            "cardinality": cardinality,
            "optional": optional,
            "kind": "Attribute",
            "read_only": False,
        }

    def kind(attributes: dict[str, Any], relationships: dict[str, Any] | None = None) -> dict[str, Any]:
        return {
            "human_friendly_id": [f"{next(iter(attributes))}__value"],
            "uniqueness_constraints": [],
            "attributes": attributes,
            "relationships": relationships or {},
        }

    return {
        "BuiltinTag": kind({"name": attribute()}),
        "LocationSite": kind({"name": attribute(), "description": attribute(optional=True)}),
        "IpamVRF": kind({"name": attribute()}),
        "DcimDevice": kind(
            {"name": attribute(), "serial": attribute(optional=True), "vendor": attribute(optional=True)},
            {
                "site": relationship("LocationSite", optional=False),
                "tags": relationship("BuiltinTag", optional=True, cardinality="many"),
            },
        ),
        "IpamIPAddress": kind({"address": attribute("IPHost")}, {"vrf": relationship("IpamVRF", optional=True)}),
    }


def _configuration() -> SyncInstance:
    """A configuration with plain attributes, a nested attribute and three kinds of reference.

    Each `mapping` of an entry is an endpoint relative to `api_endpoint`, as the rule
    `relative-mapping-endpoints` of the declaration requires. `inventory/devices` has two segments:
    the adapter reads the records under the last one, `devices`.
    """

    def field(name: str, mapping: str | None = None, *, reference: str | None = None) -> SchemaMappingField:
        return SchemaMappingField(name=name, mapping=mapping or name, reference=reference)

    def entry(kind: str, resource: str, identifier: str, fields: list[SchemaMappingField]) -> SchemaMappingModel:
        return SchemaMappingModel(name=kind, mapping=resource, identifiers=[identifier], fields=fields)

    return SyncInstance(
        name="genericrestapi-project-parity",
        directory=".",
        # A token that is not a secret: no request leaves the process (see `answer_requests`).
        source=SyncAdapter(
            name=NAME,
            settings={"url": SOURCE_URL, "token": "recorded-responses-only", "api_endpoint": "/api/v0"},
        ),
        destination=SyncAdapter(name="infrahub", settings={"url": "https://infrahub.invalid"}),
        order=list(ORDER),
        schema_mapping=[
            entry("BuiltinTag", "tags", "name", [field("name")]),
            entry("LocationSite", "sites", "name", [field("name"), field("description")]),
            entry("IpamVRF", "vrfs", "name", [field("name")]),
            entry(
                "DcimDevice",
                "inventory/devices",
                "name",
                [
                    field("name"),
                    field("serial"),
                    field("vendor", "hardware.vendor"),
                    field("site", reference="LocationSite"),
                    field("tags", reference="BuiltinTag"),
                ],
            ),
            entry("IpamIPAddress", "ip-addresses", "address", [field("address"), field("vrf", reference="IpamVRF")]),
        ],
    )


def _nested(source_id: str) -> dict[str, Any]:
    """A nested record, as a REST API returns a reference."""
    return {"id": source_id, "url": f"{SOURCE_URL}/api/v0/{source_id}/"}


def _recorded_responses() -> dict[str, Any]:
    """The responses of the REST API, by the path of the URL.

    The response of each endpoint holds its records under the last segment of the endpoint. The
    sites are an object of records by identifier, and the other endpoints are lists: the adapter
    reads both forms.

    The device `edge-3` names a site that the source does not return, and the address `10.0.0.9/32`
    names a VRF that the source does not return, so the plan has the two outcomes of a peer that is
    not found: a record that is left out, and a record that is kept without the relationship.
    """
    return {
        "/api/v0/tags": {"tags": [{"id": "tag-20", "name": "core"}, {"id": "tag-21", "name": "edge"}]},
        "/api/v0/sites": {
            "sites": {
                "site-1": {"id": "site-1", "name": "paris", "description": "Main site"},
                "site-2": {"id": "site-2", "name": "lyon", "description": ""},
            },
        },
        "/api/v0/vrfs": {"vrfs": [{"id": "vrf-10", "name": "default", "rd": None}]},
        "/api/v0/inventory/devices": {
            "devices": [
                {
                    "id": "dev-31",
                    "name": "edge-1",
                    "serial": "SN-31",
                    "hardware": {"vendor": "Acme"},
                    "site": _nested("site-1"),
                    "tags": [_nested("tag-21"), _nested("tag-20")],
                },
                {"id": "dev-32", "name": "edge-2", "serial": "", "site": _nested("site-2"), "tags": []},
                {
                    "id": "dev-33",
                    "name": "edge-3",
                    "serial": "SN-33",
                    "site": _nested("site-999"),
                    "tags": [_nested("tag-20")],
                },
            ],
        },
        "/api/v0/ip-addresses": {
            "ip-addresses": [
                {"id": "ip-81", "address": "10.0.0.1/32", "vrf": _nested("vrf-10")},
                {"id": "ip-82", "address": "10.0.0.2/32", "vrf": None},
                {"id": "ip-83", "address": "10.0.0.9/32", "vrf": _nested("vrf-998")},
            ],
        },
    }


def _destination_nodes() -> dict[str, list[dict[str, Any]]]:
    """The nodes that Infrahub holds: one to update, one that is the same, one that the source lacks."""
    return {
        "LocationSite": [
            {"local_id": "site-paris", "name": "paris", "description": "Old description"},
            {"local_id": "site-nice", "name": "nice", "description": "Not in the source"},
        ],
        "IpamVRF": [{"local_id": "vrf-default", "name": "default"}],
    }


def test_the_plan_from_recorded_data_is_the_recorded_plan_of_the_package_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SC-002 for generic REST: the module of the Sync package gives the plan that it gave before T065.

    The plan comes from recorded responses of the REST API and recorded nodes of the destination. The
    adapter class is built by its constructor, and the shared helper `RestApiClient` of the Sync package
    sends the requests; only the transport of `requests` is replaced.
    """
    module = importlib.import_module(MODULE)
    requested = answer_requests(monkeypatch, _recorded_responses())

    from_file = plan_fingerprint_of(
        adapter_class=module.GenericrestapiAdapter,
        model_base=module.GenericrestapiModel,
        configuration=_configuration(),
        destination_schema=_destination_schema(),
        destination_nodes=_destination_nodes(),
        cache_directory=tmp_path / "package",
        monkeypatch=monkeypatch,
    )

    assert from_file.source_class.__module__ == MODULE
    assert from_file.fingerprint == EXPECTED_FINGERPRINT
    assert from_file.rows == EXPECTED_ROWS
    assert _report_of(from_file) == (EXPECTED_PROBLEMS, EXPECTED_LEFT_OUT, EXPECTED_KEPT)
    devices = {
        row["source_id"]: json.loads(row["new_value"]) for row in from_file.rows if row["resource"] == "DcimDevice"
    }
    # `edge-3` is left out; `edge-1` has the nested attribute and both kinds of reference.
    assert sorted(devices) == ["edge-1", "edge-2"]
    assert devices["edge-1"] == {"serial": "SN-31", "site": "paris", "tags": ["core", "edge"], "vendor": "Acme"}
    assert requested == EXPECTED_REQUESTS
    assert sorted(requested) == sorted(_recorded_responses())
