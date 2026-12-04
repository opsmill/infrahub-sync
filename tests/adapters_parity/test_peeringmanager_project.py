"""The Peering Manager adapter file gives the plan that the Peering Manager module of the Sync package gave (spec 031, SC-002).

The module `infrahub_sync/adapters/peeringmanager.py` and its packaged declaration left the Sync
package with task T066. Before they left, these tests compared the module and the adapter file of the
project `adapters/peeringmanager/`. The values that the module gave are now literal: the plan rows, the
plan fingerprint, the requests and the facts of the declaration.

The first tests read files of the repository only and run in the unit tier. The tests marked
`network` build the adapter file of the project, for which the installer may read the package index.
Run them with:

    uv run pytest -m network tests/adapters_parity/test_peeringmanager_project.py

The adapter subclasses the classes of the generic REST API adapter, which is part of the Sync package
(`infrahub_sync.adapters.genericrestapi`, FR-076), so the file does not carry it. The adapter has no
vendor client, so there is one build only.
"""

from __future__ import annotations

import json
import sys
import zipfile
from typing import TYPE_CHECKING, Any

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncInstance
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, read_archive, unpack
from infrahub_sync.adapter_files.declaration import (
    DECLARATION_FILE_NAME,
    RELATIVE_MAPPING_ENDPOINTS,
    parse_declaration,
)
from infrahub_sync.adapter_files.libraries import (
    PURE_PLATFORM,
    PURE_PYTHON_TAG,
    check_libraries,
    check_sync_versions,
    packaged_provided_libraries,
    target_of,
)
from infrahub_sync.configuration.capabilities import PackagedDeclarationSource
from tests.adapters_parity.harness import (
    ADAPTER_PROJECTS,
    PACKAGED_ADAPTERS,
    PACKAGED_DECLARATIONS,
    REPOSITORY_ROOT,
    answer_requests,
    build_project,
    classes_of_unpacked_file,
    declaration_facts,
    origins_in_new_process,
    plan_fingerprint_of,
)

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sync.adapter_files.build import BuiltAdapterFile
    from infrahub_sync.adapter_files.declaration import AdapterDeclaration, AdapterFileDeclaration

NAME = "peeringmanager"
DISTRIBUTION = "infrahub-sync-peeringmanager"
PACKAGE = "infrahub_sync_peeringmanager"
PROJECT = ADAPTER_PROJECTS / NAME
PROJECT_MODULE = f"{PACKAGE}.adapter"
# The adapter of the Sync package that this adapter is built on (FR-076).
BASE_MODULE = "infrahub_sync.adapters.genericrestapi"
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
        "PEERING_MANAGER_ADDRESS",
        "PEERING_MANAGER_TOKEN",
        "PEERING_MANAGER_USERNAME",
        "PEERING_MANAGER_PASSWORD",
    ),
    "request_error_modules": (),
}
"""The facts of `infrahub_sync/adapters/declarations/peeringmanager.adapter.json`, recorded before it was removed."""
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


def _source_declaration() -> AdapterFileDeclaration:
    """The source of the declaration, with the tag and the platform that the build gives a file with no compiled code."""
    document = json.loads((PROJECT / DECLARATION_FILE_NAME).read_bytes())
    document.setdefault("python_tag", PURE_PYTHON_TAG)
    document.setdefault("platform", PURE_PLATFORM)
    return parse_declaration(json.dumps(document).encode())


def _pyproject() -> dict[str, Any]:
    tomllib = pytest.importorskip("tomllib", reason="reading a pyproject.toml needs Python 3.11")
    return tomllib.loads((PROJECT / "pyproject.toml").read_text(encoding="utf-8"))


# --- Tests that read the repository only ---------------------------------------------------------


def test_the_sync_package_has_no_peeringmanager_module_and_no_peeringmanager_declaration() -> None:
    """The module and the packaged declaration left the Sync package (T066).

    The adapter imports its base classes from the generic REST API adapter of the Sync package (FR-076).
    """
    project = (PROJECT / PACKAGE / "adapter.py").read_text(encoding="utf-8")

    assert not (PACKAGED_ADAPTERS / f"{NAME}.py").exists()
    assert not (PACKAGED_DECLARATIONS / f"{NAME}.adapter.json").exists()
    assert PackagedDeclarationSource().get(NAME) is None
    assert f"from {BASE_MODULE} import GenericrestapiAdapter, GenericrestapiModel\n" in project
    assert "infrahub_sync_genericrestapi" not in project
    assert "\nfrom ." not in project


def test_the_source_declaration_states_the_recorded_facts() -> None:
    """Allowed settings, credential settings and fields, incremental extraction, rules, hints, error modules."""
    _assert_recorded_facts(_source_declaration())


def test_the_source_declaration_names_the_classes_of_the_project() -> None:
    """`entry` names the package of the project, and the declaration supports this Sync version."""
    source = _source_declaration()

    assert source.entry.adapter == f"{PROJECT_MODULE}:PeeringmanagerAdapter"
    assert source.entry.model == f"{PROJECT_MODULE}:PeeringmanagerModel"
    assert check_sync_versions(source, packaged_provided_libraries().sync_version) == ()


def test_the_project_requires_sync_alone_and_no_vendor_client() -> None:
    """One version, and one range of Sync versions: the generic REST API adapter is part of Sync (FR-076)."""
    project = _pyproject()["project"]
    source = _source_declaration()
    requirements = {requirement.name: requirement for requirement in map(Requirement, project["dependencies"])}

    assert project["name"] == DISTRIBUTION
    assert project["version"] == source.version == "1.0.0"
    assert sorted(requirements) == ["infrahub-sync"]
    assert str(requirements["infrahub-sync"].specifier) == str(Requirement(f"x{source.sync_versions}").specifier)


def test_the_project_names_no_local_project_and_only_sync_for_development() -> None:
    """No `[tool.infrahub-sync.adapter-build]` table (T148), and `uv` takes only Sync from the repository."""
    tool = _pyproject()["tool"]

    assert "adapter-build" not in tool.get("infrahub-sync", {})
    assert tool["uv"]["sources"] == {"infrahub-sync": {"path": "../..", "editable": True}}


def test_the_sync_project_does_not_name_the_adapter_project() -> None:
    """The adapter project is no member of a workspace of the Sync project, and is not in its lock."""
    assert DISTRIBUTION not in (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert DISTRIBUTION not in (REPOSITORY_ROOT / "uv.lock").read_text(encoding="utf-8")
    assert "[tool.uv.workspace]" not in (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")


# --- Tests that build the adapter file -----------------------------------------------------------


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> BuiltAdapterFile:
    """The adapter file of the project, built once, with no installer argument from the test."""
    return build_project(NAME, tmp_path_factory.mktemp(f"{NAME}-built"))


@pytest.fixture(scope="module")
def unpacked(built: BuiltAdapterFile, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The directory that the adapter file is unpacked into, as the worker unpacks it."""
    directory = tmp_path_factory.mktemp(f"{NAME}-unpacked") / "file"
    unpack(built.path, directory, DEFAULT_ARCHIVE_LIMITS)
    return directory


@pytest.mark.network
def test_the_file_passes_the_checks_and_has_no_compiled_code(built: BuiltAdapterFile) -> None:
    """The checks of registration find nothing, and the file is `py3` and `any`."""
    provided = packaged_provided_libraries()
    view = read_archive(built.path, DEFAULT_ARCHIVE_LIMITS)
    declaration = parse_declaration(view.declaration)

    assert (built.name, built.version) == (NAME, "1.0.0")
    assert (built.python_tag, built.platform) == (PURE_PYTHON_TAG, PURE_PLATFORM)
    assert (declaration.python_tag, declaration.platform) == (PURE_PYTHON_TAG, PURE_PLATFORM)
    assert built.path.name == "peeringmanager-1.0.0-py3-any.adapter.zip"
    assert check_sync_versions(declaration, provided.sync_version) == ()
    for machine in ("x86_64", "aarch64"):
        assert check_libraries(view, declaration, provided, target_of(provided, machine)) == ()


@pytest.mark.network
def test_the_file_carries_the_adapter_alone(built: BuiltAdapterFile) -> None:
    """One distribution: the adapter. The generic REST API adapter is part of Sync, so the file does not carry it."""
    view = read_archive(built.path, DEFAULT_ARCHIVE_LIMITS)
    carried = sorted(canonicalize_name(str(distribution.name)) for distribution in view.distributions)
    top_level = sorted({member.split("/", 1)[0] for member in view.members if "/" in member})

    assert carried == [DISTRIBUTION]
    assert top_level == [PACKAGE, f"{PACKAGE}-1.0.0.dist-info"]
    with zipfile.ZipFile(built.path) as archive:
        # The module of the file is the module of the project, byte for byte.
        assert archive.read(f"{PACKAGE}/adapter.py") == (PROJECT / PACKAGE / "adapter.py").read_bytes()


@pytest.mark.network
def test_the_file_states_the_requirements_of_the_project_and_no_path(built: BuiltAdapterFile) -> None:
    """The paths of the checkouts that development uses are in no member of the file."""
    with zipfile.ZipFile(built.path) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    metadata = members[f"{PACKAGE}-1.0.0.dist-info/METADATA"].decode()
    requires = sorted(line.removeprefix("Requires-Dist: ") for line in metadata.splitlines() if "Requires-Dist" in line)

    # The build process writes each requirement of `pyproject.toml` as the project states it.
    assert requires == ["infrahub-sync>=3.0.0a1,<4"]
    for name, content in members.items():
        assert b"file://" not in content, name
        assert str(REPOSITORY_ROOT).encode() not in content, name
    assert not any(name.endswith(("direct_url.json", ".pyc")) for name in members)


@pytest.mark.network
def test_a_second_build_gives_the_same_file(built: BuiltAdapterFile, tmp_path: Path) -> None:
    again = build_project(NAME, tmp_path)

    assert again.sha256 == built.sha256


@pytest.mark.network
def test_the_declaration_of_the_file_states_the_recorded_facts(built: BuiltAdapterFile) -> None:
    """The declaration that registration reads from the file states the facts of the packaged declaration."""
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)

    _assert_recorded_facts(declaration)
    assert declaration == _source_declaration()


@pytest.mark.network
def test_a_new_process_loads_the_adapter_classes_from_the_file_and_the_base_classes_from_sync(
    built: BuiltAdapterFile, unpacked: Path
) -> None:
    """With the unpacked file appended to the import path, the adapter classes come from the file, and the
    base classes from the generic REST API adapter of the Sync package (FR-076)."""
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)
    own = [declaration.entry.adapter, declaration.entry.model]
    base = [f"{BASE_MODULE}:GenericrestapiAdapter", f"{BASE_MODULE}:GenericrestapiModel"]

    origins = origins_in_new_process(unpacked, [*own, *base])

    own_origin = (unpacked / PACKAGE / "adapter.py").resolve()
    base_origin = (PACKAGED_ADAPTERS / "genericrestapi.py").resolve()
    assert origins == {**dict.fromkeys(own, (own_origin, True)), **dict.fromkeys(base, (base_origin, True))}
    assert REPOSITORY_ROOT not in own_origin.parents


# --- The plan from recorded data (SC-002) --------------------------------------------------------

ORDER = ["OrganizationProvider", "InfraAutonomousSystem", "InfraBGPPeerGroup", "InfraIXP", "InfraIXPConnection"]
SOURCE_URL = "https://source.invalid"

EXPECTED_FINGERPRINT = "327fd847b5cfb4b3f339300047aff1f57b1050b5b43fefe34af399a2d8f05976"
"""The plan fingerprint (ADR 0007) of the recorded data, recorded from the module of the Sync package.

The module `infrahub_sync/adapters/peeringmanager.py` gave this value. The adapter file must keep
giving it once the module is removed.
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
_AS64500 = '{"description": "AS64500 - Example Transit", "name": "Example Transit", "organization": "Example Transit"}'
_AS64501 = '{"description": "AS64501 - Example Peer", "name": "Example Peer", "organization": "Example Peer"}'
_PARIS_1 = '{"internet_exchange_point": "ix-paris", "peer_groups": ["peers", "transit"], "vlan": 100}'
_PARIS_2 = (
    '{"internet_exchange_point": "ix-paris", '
    '"peer_groups": ["infrahub-sync:not-in-source:InfraBGPPeerGroup:998", "transit"], "vlan": null}'
)
_EXPECTED_ROW_VALUES = (
    ("create", "OrganizationProvider", "Example Transit", "", "", "", "", "", "", ""),
    ("create", "OrganizationProvider", "Example Peer", "", "", "", "", "", "", ""),
    ("create", "InfraAutonomousSystem", "64500", "", "", "", _AS64500, "", "", ""),
    ("create", "InfraAutonomousSystem", "64501", "", "", "", _AS64501, "", "", ""),
    ("create", "InfraBGPPeerGroup", "peers", "", "", "", '{"status": "maintenance"}', "", "", ""),
    (
        "update",
        "InfraIXP",
        "ix-paris",
        "",
        "",
        '{"description": "Old description"}',
        '{"description": "Paris exchange"}',
        "",
        "",
        "",
    ),
    ("create", "InfraIXP", "ix-nice", "", "", "", '{"description": ""}', "", "", ""),
    ("create", "InfraIXPConnection", "ix-paris-1", "", "", "", _PARIS_1, "", "", ""),
    ("create", "InfraIXPConnection", "ix-paris-2", "", "", "", _PARIS_2, "", "", ""),
)
EXPECTED_ROWS = tuple(dict(zip(_ROW_COLUMNS, values, strict=True)) for values in _EXPECTED_ROW_VALUES)
"""The rows of the plan of the recorded data, recorded from the module of the Sync package."""
EXPECTED_REQUESTS = [
    "/api/peering/autonomous-systems",
    "/api/peering/autonomous-systems",
    "/api/peering/bgp-groups",
    "/api/peering/internet-exchanges",
    "/api/net/connections",
]
"""The requests in the order the adapter sends them: one read for each element of `ORDER`.

`OrganizationProvider` and `InfraAutonomousSystem` both read the autonomous systems.
"""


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
        "OrganizationProvider": kind({"name": attribute()}),
        "InfraAutonomousSystem": kind(
            {"asn": attribute("Number"), "name": attribute(), "description": attribute(optional=True)},
            {"organization": relationship("OrganizationProvider", optional=False)},
        ),
        "InfraBGPPeerGroup": kind({"name": attribute(), "status": attribute(optional=True)}),
        "InfraIXP": kind({"name": attribute(), "description": attribute(optional=True)}),
        "InfraIXPConnection": kind(
            {"name": attribute(), "vlan": attribute("Number", optional=True)},
            {
                "internet_exchange_point": relationship("InfraIXP", optional=False),
                "peer_groups": relationship("InfraBGPPeerGroup", optional=True, cardinality="many"),
            },
        ),
    }


def _configuration() -> SyncInstance:
    """A configuration that states the address and the token only: the adapter adds its own defaults.

    The settings state no `api_endpoint`, no `auth_method` and no `response_key_pattern`. The adapter
    sets `/api`, `token` and `results`, which is what it adds to the generic REST adapter. Each
    `mapping` of an entry is an endpoint relative to `/api`, as the rule `relative-mapping-endpoints`
    of the declaration requires.
    """

    def field(name: str, mapping: str | None = None, *, reference: str | None = None) -> SchemaMappingField:
        return SchemaMappingField(name=name, mapping=mapping or name, reference=reference)

    def entry(kind: str, resource: str, identifier: str, fields: list[SchemaMappingField]) -> SchemaMappingModel:
        return SchemaMappingModel(name=kind, mapping=resource, identifiers=[identifier], fields=fields)

    return SyncInstance(
        name="peeringmanager-project-parity",
        directory=".",
        # A token that is not a secret: no request leaves the process (see `answer_requests`).
        source=SyncAdapter(name=NAME, settings={"url": SOURCE_URL, "token": "recorded-responses-only"}),
        destination=SyncAdapter(name="infrahub", settings={"url": "https://infrahub.invalid"}),
        order=list(ORDER),
        schema_mapping=[
            entry("OrganizationProvider", "peering/autonomous-systems", "name", [field("name")]),
            entry(
                "InfraAutonomousSystem",
                "peering/autonomous-systems",
                "asn",
                [
                    field("asn"),
                    field("name"),
                    field("description", "display"),
                    field("organization", "provider", reference="OrganizationProvider"),
                ],
            ),
            entry("InfraBGPPeerGroup", "peering/bgp-groups", "name", [field("name"), field("status", "status.value")]),
            entry("InfraIXP", "peering/internet-exchanges", "name", [field("name"), field("description")]),
            entry(
                "InfraIXPConnection",
                "net/connections",
                "name",
                [
                    field("name"),
                    field("vlan"),
                    field("internet_exchange_point", reference="InfraIXP"),
                    field("peer_groups", "bgp_groups", reference="InfraBGPPeerGroup"),
                ],
            ),
        ],
    )


def _nested(source_id: int) -> dict[str, Any]:
    """A nested record, as Peering Manager returns a reference."""
    return {"id": source_id, "url": f"{SOURCE_URL}/api/{source_id}/"}


def _recorded_responses() -> dict[str, Any]:
    """The responses of Peering Manager, by the path of the URL: the records of each endpoint are under `results`.

    The connection `ix-lyon-1` names an internet exchange that the source does not return, and
    `ix-paris-2` names a group that the source does not return, so the plan has the two outcomes of
    a peer that is not found: a record that is left out, and a record that is kept with a marker for the peer.
    """

    def page(*records: dict[str, Any]) -> dict[str, Any]:
        return {"count": len(records), "next": None, "previous": None, "results": list(records)}

    return {
        "/api/peering/autonomous-systems": page(
            {
                "id": 1,
                "asn": 64500,
                "name": "Example Transit",
                "display": "AS64500 - Example Transit",
                "provider": _nested(1),
            },
            {
                "id": 2,
                "asn": 64501,
                "name": "Example Peer",
                "display": "AS64501 - Example Peer",
                "provider": _nested(2),
            },
        ),
        "/api/peering/bgp-groups": page(
            {"id": 11, "name": "transit", "status": {"value": "enabled", "label": "Enabled"}},
            {"id": 12, "name": "peers", "status": {"value": "maintenance", "label": "Maintenance"}},
        ),
        "/api/peering/internet-exchanges": page(
            {"id": 21, "name": "ix-paris", "description": "Paris exchange"},
            {"id": 22, "name": "ix-nice", "description": ""},
        ),
        "/api/net/connections": page(
            {
                "id": 31,
                "name": "ix-paris-1",
                "vlan": 100,
                "internet_exchange_point": _nested(21),
                "bgp_groups": [_nested(12), _nested(11)],
            },
            {
                "id": 32,
                "name": "ix-paris-2",
                "vlan": None,
                "internet_exchange_point": _nested(21),
                "bgp_groups": [_nested(11), _nested(998)],
            },
            {"id": 33, "name": "ix-lyon-1", "vlan": 300, "internet_exchange_point": _nested(999), "bgp_groups": []},
        ),
    }


def _destination_nodes() -> dict[str, list[dict[str, Any]]]:
    """The nodes that Infrahub holds: one to update, one that the source lacks."""
    return {
        "InfraIXP": [
            {"local_id": "ixp-paris", "name": "ix-paris", "description": "Old description"},
            {"local_id": "ixp-berlin", "name": "ix-berlin", "description": "Not in the source"},
        ],
        "InfraBGPPeerGroup": [{"local_id": "group-transit", "name": "transit", "status": "enabled"}],
    }


# The actions of the plan, by kind, action and source identifier. `ix-lyon-1` is left out: its internet
# exchange is not in the source. `transit` and `ix-berlin` give no action.
EXPECTED_ACTIONS: list[tuple[str, str, str]] = [
    ("InfraAutonomousSystem", "create", "64500"),
    ("InfraAutonomousSystem", "create", "64501"),
    ("InfraBGPPeerGroup", "create", "peers"),
    ("InfraIXP", "create", "ix-nice"),
    ("InfraIXP", "update", "ix-paris"),
    ("InfraIXPConnection", "create", "ix-paris-1"),
    ("InfraIXPConnection", "create", "ix-paris-2"),
    ("OrganizationProvider", "create", "Example Peer"),
    ("OrganizationProvider", "create", "Example Transit"),
]
# `ix-paris-2` keeps the group that the source returns, and a marker for the one that it does not return.
EXPECTED_CONNECTIONS: dict[str, Any] = {
    "ix-paris-1": {"internet_exchange_point": "ix-paris", "peer_groups": ["peers", "transit"], "vlan": 100},
    "ix-paris-2": {
        "internet_exchange_point": "ix-paris",
        "peer_groups": ["infrahub-sync:not-in-source:InfraBGPPeerGroup:998", "transit"],
        "vlan": None,
    },
}


@pytest.mark.network
def test_the_plan_from_recorded_data_is_the_recorded_plan_of_the_package_module(
    built: BuiltAdapterFile, unpacked: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SC-002 for Peering Manager: the adapter file gives the plan rows and fingerprint that the module of the package gave.

    The plan comes from recorded responses and recorded nodes of the destination. The adapter class is
    built by its constructor, and it subclasses the generic REST API adapter of the Sync package. The
    shared helper `RestApiClient` of the Sync package sends the requests; only the transport of
    `requests` is replaced.
    """
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)
    for name in ("PEERING_MANAGER_ADDRESS", "PEERING_MANAGER_URL", "PEERING_MANAGER_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    requested = answer_requests(monkeypatch, _recorded_responses())

    with classes_of_unpacked_file(unpacked, declaration.entry.adapter, declaration.entry.model) as (adapter, model):
        adapter_file = sys.modules[adapter.__module__].__file__
        assert adapter_file is not None
        assert str(adapter_file) == str((unpacked / PACKAGE / "adapter.py").resolve())
        # The base classes of the file's classes are those of the Sync package (FR-076).
        sync_base = sys.modules[BASE_MODULE]
        assert str(sync_base.__file__) == str((PACKAGED_ADAPTERS / "genericrestapi.py").resolve())
        assert issubclass(adapter, sync_base.GenericrestapiAdapter)
        assert issubclass(model, sync_base.GenericrestapiModel)
        from_file = plan_fingerprint_of(
            adapter_class=adapter,
            model_base=model,
            configuration=_configuration(),
            destination_schema=_destination_schema(),
            destination_nodes=_destination_nodes(),
            cache_directory=tmp_path / "file",
            monkeypatch=monkeypatch,
        )
    assert PROJECT_MODULE not in sys.modules

    assert from_file.source_class.__module__ == PROJECT_MODULE
    assert from_file.fingerprint == EXPECTED_FINGERPRINT
    assert from_file.rows == EXPECTED_ROWS
    # The exact actions of the plan: it creates, updates, and leaves a record out.
    actions = sorted((row["resource"], row["action"], row["source_id"]) for row in from_file.rows)
    assert actions == EXPECTED_ACTIONS
    connections = {
        row["source_id"]: json.loads(row["new_value"])
        for row in from_file.rows
        if row["resource"] == "InfraIXPConnection"
    }
    assert connections == EXPECTED_CONNECTIONS
    assert requested == EXPECTED_REQUESTS
    assert set(requested) == set(_recorded_responses())
