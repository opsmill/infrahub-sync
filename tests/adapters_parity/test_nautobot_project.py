"""The Nautobot adapter file gives the plan that the Nautobot module of the Sync package gave (spec 031, SC-002).

The module `infrahub_sync/adapters/nautobot.py` and its packaged declaration left the Sync package with
task T064. Before they left, these tests compared the module and the adapter file of the project
`adapters/nautobot/`. The values that the module gave are now literal: the plan rows, the plan
fingerprint and the facts of the declaration.

The first tests read files of the repository only and run in the unit tier. The tests marked
`network` build the adapter file of the project, for which the installer reads the package index for
`pynautobot`. Run them with:

    uv run pytest -m network tests/adapters_parity/test_nautobot_project.py

Sync no longer provides `pynautobot`, so the file carries it.
"""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from packaging.requirements import Requirement

from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncInstance
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, read_archive, unpack
from infrahub_sync.adapter_files.declaration import DECLARATION_FILE_NAME, parse_declaration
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
    from infrahub_sync.adapter_files.build import BuiltAdapterFile
    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration

NAME = "nautobot"
VENDOR_CLIENT = "pynautobot"
VENDOR_CLIENT_RANGE = "<3,>=2.5"
PROJECT = ADAPTER_PROJECTS / NAME
PROJECT_MODULE = "infrahub_sync_nautobot.adapter"

EXPECTED_DECLARATION_FACTS: dict[str, Any] = {
    "name": NAME,
    "roles": ("source",),
    "allowed_settings": ("depth", "token", "url", "verify_ssl"),
    "credential_setting_paths": ("token",),
    "incremental_extraction": True,
    "rules": (),
    "credential_environment_hints": ("NAUTOBOT_ADDRESS", "NAUTOBOT_TOKEN"),
    "request_error_modules": ("pynautobot.",),
}
"""The facts of `infrahub_sync/adapters/declarations/nautobot.adapter.json`, recorded before it was removed."""


def _source_declaration() -> AdapterFileDeclaration:
    """The source of the declaration, with the tag and the platform that the build gives a file with no compiled code."""
    document = json.loads((PROJECT / DECLARATION_FILE_NAME).read_bytes())
    document.setdefault("python_tag", PURE_PYTHON_TAG)
    document.setdefault("platform", PURE_PLATFORM)
    return parse_declaration(json.dumps(document).encode())


def _assert_recorded_facts(declaration: AdapterFileDeclaration) -> None:
    """The declaration states the facts that the packaged declaration stated."""
    facts = declaration_facts(declaration, ({}, {"url": "https://nautobot.invalid", "verify_ssl": False, "depth": 1}))
    assert {fact: facts[fact] for fact in EXPECTED_DECLARATION_FACTS} == EXPECTED_DECLARATION_FACTS
    assert facts["credential_fields"].fixed == {"token": "token"}
    assert facts["credential_fields"].by_setting is None
    assert [dict(field_map.settings) for field_map in facts["credential_field_maps"]] == [{"token": "token"}] * 2
    capabilities = facts["capabilities"]
    assert capabilities.roles == frozenset({"source"})
    assert capabilities.allowed_settings == frozenset({"depth", "token", "url", "verify_ssl"})
    assert capabilities.credential_setting_paths == ("token",)
    assert capabilities.incremental_extraction is True
    assert capabilities.supported_destination_write_operations == frozenset()
    assert capabilities.destination_schema_validation is False


# --- Tests that read the repository only ---------------------------------------------------------


def test_the_sync_package_has_no_nautobot_module_no_nautobot_declaration_and_no_vendor_client() -> None:
    """The module, the packaged declaration and `pynautobot` left the Sync package."""
    tomllib = pytest.importorskip("tomllib", reason="reading a pyproject.toml needs Python 3.11")
    project = tomllib.loads((REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    requirements = [
        *project["dependencies"],
        *(item for items in project["optional-dependencies"].values() for item in items),
    ]

    assert not (PACKAGED_ADAPTERS / f"{NAME}.py").exists()
    assert not (PACKAGED_DECLARATIONS / f"{NAME}.adapter.json").exists()
    assert PackagedDeclarationSource().get(NAME) is None
    assert VENDOR_CLIENT not in {library.name for library in packaged_provided_libraries().libraries}
    assert VENDOR_CLIENT not in {Requirement(item).name for item in requirements}


def test_the_source_declaration_states_the_recorded_facts() -> None:
    """Allowed settings, credential settings and fields, incremental extraction, rules, hints, error modules."""
    _assert_recorded_facts(_source_declaration())


def test_the_source_declaration_names_the_classes_of_the_project() -> None:
    """`entry` names the package of the project, and the declaration supports this Sync version."""
    source = _source_declaration()

    assert source.entry.adapter == f"{PROJECT_MODULE}:NautobotAdapter"
    assert source.entry.model == f"{PROJECT_MODULE}:NautobotModel"
    assert check_sync_versions(source, packaged_provided_libraries().sync_version) == ()


def test_the_project_states_the_version_of_its_declaration_and_the_range_of_the_vendor_client() -> None:
    """One version, one range of Sync versions, and the range of `pynautobot` that the Sync package had."""
    tomllib = pytest.importorskip("tomllib", reason="reading a pyproject.toml needs Python 3.11")
    project = tomllib.loads((PROJECT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    source = _source_declaration()
    requirements = {requirement.name: requirement for requirement in map(Requirement, project["dependencies"])}

    assert project["name"] == "infrahub-sync-nautobot"
    assert project["version"] == source.version
    assert sorted(requirements) == ["infrahub-sync", VENDOR_CLIENT]
    assert str(requirements["infrahub-sync"].specifier) == str(Requirement(f"x{source.sync_versions}").specifier)
    assert str(requirements[VENDOR_CLIENT].specifier) == VENDOR_CLIENT_RANGE


def test_the_sync_project_does_not_name_the_adapter_project() -> None:
    """The adapter project is no member of a workspace of the Sync project, and is not in its lock."""
    assert "infrahub-sync-nautobot" not in (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "infrahub-sync-nautobot" not in (REPOSITORY_ROOT / "uv.lock").read_text(encoding="utf-8")
    assert "[tool.uv.workspace]" not in (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")


# --- Tests that build the adapter file -----------------------------------------------------------


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> BuiltAdapterFile:
    """The adapter file of the project, built once for the libraries that this Sync release provides."""
    return build_project(NAME, tmp_path_factory.mktemp("nautobot-file"), provided=packaged_provided_libraries())


@pytest.fixture(scope="module")
def unpacked(built: BuiltAdapterFile, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The directory that the adapter file is unpacked into, as the worker unpacks it."""
    directory = tmp_path_factory.mktemp("nautobot-unpacked") / "file"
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
    assert built.path.name == "nautobot-1.0.0-py3-any.adapter.zip"
    assert check_sync_versions(declaration, provided.sync_version) == ()
    for machine in ("x86_64", "aarch64"):
        assert check_libraries(view, declaration, provided, target_of(provided, machine)) == ()


@pytest.mark.network
def test_the_file_carries_the_vendor_client(built: BuiltAdapterFile) -> None:
    """Sync does not provide `pynautobot`, so the file holds it next to the adapter."""
    view = read_archive(built.path, DEFAULT_ARCHIVE_LIMITS)
    carried = sorted(distribution.name for distribution in view.distributions)
    top_level = sorted({member.split("/", 1)[0] for member in view.members if "/" in member})

    assert carried == ["infrahub-sync-nautobot", VENDOR_CLIENT]
    # `pynautobot` needs `requests`, `urllib3` and `packaging` only, and Sync provides all three.
    assert {name for name in top_level if not name.endswith(".dist-info")} == {"infrahub_sync_nautobot", VENDOR_CLIENT}


@pytest.mark.network
def test_the_file_states_the_requirements_of_the_project_and_no_path(built: BuiltAdapterFile) -> None:
    """The path of the Sync checkout that development uses is in no member of the file."""
    with zipfile.ZipFile(built.path) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    metadata = members["infrahub_sync_nautobot-1.0.0.dist-info/METADATA"].decode()
    requires = sorted(line.removeprefix("Requires-Dist: ") for line in metadata.splitlines() if "Requires-Dist" in line)

    # The build process writes each requirement of `pyproject.toml` as the project states it.
    assert requires == ["infrahub-sync>=3.0.0a1,<4", "pynautobot>=2.5,<3"]
    for name, content in members.items():
        assert b"file://" not in content, name
        assert str(REPOSITORY_ROOT).encode() not in content, name
    assert not any(name.endswith(("direct_url.json", ".pyc")) for name in members)


@pytest.mark.network
def test_the_declaration_of_the_file_states_the_recorded_facts(built: BuiltAdapterFile) -> None:
    """The declaration that registration reads from the file states the facts of the packaged declaration."""
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)

    _assert_recorded_facts(declaration)
    assert declaration == _source_declaration()


@pytest.mark.network
def test_a_new_process_loads_the_adapter_classes_from_the_file(built: BuiltAdapterFile, unpacked: Path) -> None:
    """With the unpacked file appended to the import path, both classes come from the file."""
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)
    entries = [declaration.entry.adapter, declaration.entry.model]

    origins = origins_in_new_process(unpacked, entries)

    expected = (unpacked / "infrahub_sync_nautobot" / "adapter.py").resolve()
    assert origins == dict.fromkeys(entries, (expected, True))
    assert REPOSITORY_ROOT not in expected.parents


# --- The plan from recorded data (SC-002) --------------------------------------------------------

ORDER = ["BuiltinTag", "LocationSite", "IpamNamespace", "DcimDevice", "IpamPrefix"]
NAUTOBOT_URL = "https://nautobot.invalid"

EXPECTED_FINGERPRINT = "e7c300ba1cd4c5f770409cc86ddfc643cf231418cb001a4f2669b18c726fb923"
"""The plan fingerprint (ADR 0007) of the recorded data, recorded from the module of the Sync package.

The module `infrahub_sync/adapters/nautobot.py` gave this value before it was removed. The adapter file
must keep giving it: the comparison "module equals file" ends with the module.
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
    ("create", "LocationSite", "lyon", "", "", "", '{"description": "", "source": "nautobot"}', "", "", ""),
    (
        "create",
        "DcimDevice",
        "edge-1",
        "",
        "",
        "",
        '{"serial": "SN-31", "site": "paris", "tags": ["core", "edge"]}',
        "",
        "",
        "",
    ),
    ("create", "DcimDevice", "edge-2", "", "", "", '{"serial": "", "site": "lyon", "tags": []}', "", "", ""),
    ("create", "IpamPrefix", "10.0.0.0/24", "", "", "", '{"namespace": "Global"}', "", "", ""),
    ("create", "IpamPrefix", "10.0.1.0/24", "", "", "", '{"namespace": null}', "", "", ""),
    (
        "create",
        "IpamPrefix",
        "10.9.0.0/24",
        "",
        "",
        "",
        '{"namespace": "infrahub-sync:not-in-source:IpamNamespace:bbbbbbbb-0000-0000-0000-000000000998"}',
        "",
        "",
        "",
    ),
)
EXPECTED_ROWS = tuple(dict(zip(_ROW_COLUMNS, values, strict=True)) for values in _EXPECTED_ROW_VALUES)
"""The rows of the plan of the recorded data, recorded from the module of the Sync package.

The device `edge-3` names a location that the source does not return, so it has no row. The prefix
`10.9.0.0/24` names a namespace that the source does not return, so it keeps the marker of a peer that
is not in the source.
"""
EXPECTED_REQUESTS = (
    "/api/",
    "/api/dcim/devices/",
    "/api/dcim/locations/",
    "/api/extras/tags/",
    "/api/ipam/namespaces/",
    "/api/ipam/prefixes/",
)


def _uuid(group: str, number: int) -> str:
    """An identifier in the form that Nautobot gives a record."""
    return f"{group * 8}-0000-0000-0000-{number:012d}"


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
        "LocationSite": kind(
            {"name": attribute(), "description": attribute(optional=True), "source": attribute(optional=True)}
        ),
        "IpamNamespace": kind({"name": attribute()}),
        "DcimDevice": kind(
            {"name": attribute(), "serial": attribute(optional=True)},
            {
                "site": relationship("LocationSite", optional=False),
                "tags": relationship("BuiltinTag", optional=True, cardinality="many"),
            },
        ),
        "IpamPrefix": kind(
            {"prefix": attribute("IPNetwork")}, {"namespace": relationship("IpamNamespace", optional=True)}
        ),
    }


def _configuration() -> SyncInstance:
    """A configuration with `depth`, a static value, plain attributes and three kinds of reference."""

    def field(
        name: str, mapping: str | None = None, *, reference: str | None = None, static: str | None = None
    ) -> SchemaMappingField:
        if static is not None:
            return SchemaMappingField(name=name, static=static)
        return SchemaMappingField(name=name, mapping=mapping or name, reference=reference)

    def entry(kind: str, resource: str, identifier: str, fields: list[SchemaMappingField]) -> SchemaMappingModel:
        return SchemaMappingModel(name=kind, mapping=resource, identifiers=[identifier], fields=fields)

    return SyncInstance(
        name="nautobot-project-parity",
        directory=".",
        # A token that is not a secret: no request leaves the process (see `answer_requests`).
        source=SyncAdapter(name=NAME, settings={"url": NAUTOBOT_URL, "token": "recorded-responses-only", "depth": 1}),
        destination=SyncAdapter(name="infrahub", settings={"url": "https://infrahub.invalid"}),
        order=list(ORDER),
        schema_mapping=[
            entry("BuiltinTag", "extras.tags", "name", [field("name")]),
            entry(
                "LocationSite",
                "dcim.locations",
                "name",
                [field("name"), field("description"), field("source", static="nautobot")],
            ),
            entry("IpamNamespace", "ipam.namespaces", "name", [field("name")]),
            entry(
                "DcimDevice",
                "dcim.devices",
                "name",
                [
                    field("name"),
                    field("serial"),
                    field("site", "location", reference="LocationSite"),
                    field("tags", reference="BuiltinTag"),
                ],
            ),
            entry(
                "IpamPrefix",
                "ipam.prefixes",
                "prefix",
                [field("prefix"), field("namespace", reference="IpamNamespace")],
            ),
        ],
    )


def _page(path: str, results: list[dict[str, Any]]) -> dict[str, Any]:
    """One response of the Nautobot REST API: a list with every record of the endpoint."""
    for record in results:
        record.setdefault("url", f"{NAUTOBOT_URL}/api/{path}/{record['id']}/")
    return {"count": len(results), "next": None, "previous": None, "results": results}


def _nested(path: str, source_id: str, name: str) -> dict[str, Any]:
    """A nested record, as Nautobot returns a reference with `depth=1`."""
    return {
        "id": source_id,
        "object_type": path.replace("/", ".").removesuffix("s"),
        "url": f"{NAUTOBOT_URL}/api/{path}/{source_id}/",
        "name": name,
        "display": name,
    }


def _recorded_responses() -> dict[str, Any]:
    """The responses of the Nautobot REST API, by the path of the URL.

    The device `edge-3` names a location that the source does not return, and the prefix
    `10.9.0.0/24` names a namespace that the source does not return, so the plan has the two outcomes
    of a peer that is not found: a record that is left out, and a record that is kept without the
    relationship.
    """
    paris = _nested("dcim/locations", _uuid("a", 1), "paris")
    lyon = _nested("dcim/locations", _uuid("a", 2), "lyon")
    absent_location = _nested("dcim/locations", _uuid("a", 999), "absent")
    core = _nested("extras/tags", _uuid("c", 20), "core")
    edge = _nested("extras/tags", _uuid("c", 21), "edge")
    global_namespace = _nested("ipam/namespaces", _uuid("b", 10), "Global")
    absent_namespace = _nested("ipam/namespaces", _uuid("b", 998), "absent")
    return {
        # `pynautobot` reads the header `API-Version` of this response when the client is built. The
        # recorded response has no such header, which the client accepts.
        "/api/": {},
        "/api/extras/tags/": _page(
            "extras/tags", [{"id": _uuid("c", 20), "name": "core"}, {"id": _uuid("c", 21), "name": "edge"}]
        ),
        "/api/dcim/locations/": _page(
            "dcim/locations",
            [
                {"id": _uuid("a", 1), "name": "paris", "description": "Main site"},
                {"id": _uuid("a", 2), "name": "lyon", "description": ""},
            ],
        ),
        "/api/ipam/namespaces/": _page("ipam/namespaces", [{"id": _uuid("b", 10), "name": "Global"}]),
        "/api/dcim/devices/": _page(
            "dcim/devices",
            [
                {"id": _uuid("d", 31), "name": "edge-1", "serial": "SN-31", "location": paris, "tags": [edge, core]},
                {"id": _uuid("d", 32), "name": "edge-2", "serial": "", "location": lyon, "tags": []},
                {
                    "id": _uuid("d", 33),
                    "name": "edge-3",
                    "serial": "SN-33",
                    "location": absent_location,
                    "tags": [core],
                },
            ],
        ),
        "/api/ipam/prefixes/": _page(
            "ipam/prefixes",
            [
                {"id": _uuid("e", 81), "prefix": "10.0.0.0/24", "namespace": global_namespace},
                {"id": _uuid("e", 82), "prefix": "10.0.1.0/24", "namespace": None},
                {"id": _uuid("e", 83), "prefix": "10.9.0.0/24", "namespace": absent_namespace},
            ],
        ),
    }


def _destination_nodes() -> dict[str, list[dict[str, Any]]]:
    """The nodes that Infrahub holds: one to update, one that is the same, one that the source lacks."""
    return {
        "LocationSite": [
            {"local_id": "site-paris", "name": "paris", "description": "Old description", "source": "nautobot"},
            {"local_id": "site-nice", "name": "nice", "description": "Not in Nautobot", "source": "nautobot"},
        ],
        "IpamNamespace": [{"local_id": "namespace-global", "name": "Global"}],
    }


@pytest.mark.network
def test_the_plan_from_recorded_data_is_the_recorded_plan_of_the_package_module(
    built: BuiltAdapterFile, unpacked: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SC-002 for Nautobot: the adapter file gives the plan rows and fingerprint that the module of the package gave.

    The plan comes from recorded responses of the Nautobot REST API and recorded nodes of the
    destination. The adapter class is built by its constructor, and the `pynautobot` that the file
    carries sends the requests; only the transport of `requests` is replaced.
    """
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)
    requested = answer_requests(monkeypatch, _recorded_responses())

    with classes_of_unpacked_file(unpacked, declaration.entry.adapter, declaration.entry.model) as (adapter, model):
        vendor_client_file = sys.modules[VENDOR_CLIENT].__file__
        assert vendor_client_file is not None
        assert unpacked.resolve() in Path(vendor_client_file).resolve().parents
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
    assert tuple(sorted(set(requested))) == EXPECTED_REQUESTS
