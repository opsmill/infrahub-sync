"""The ACI adapter file gives the plan that the ACI module of the Sync package gave (spec 031, SC-002).

The module `infrahub_sync/adapters/aci.py` and its packaged declaration left the Sync package with
task T068. Before they left, these tests compared the module and the adapter file of the project
`adapters/aci/`. The values that the module gave are now literal: the plan rows, the plan
fingerprint, the requests, the mapping of the devices and the facts of the declaration.

The first tests read files of the repository only and run in the unit tier. The tests marked
`network` build the adapter file of the project. Run them with:

    uv run pytest -m network tests/adapters_parity/test_aci_project.py

The adapter has no vendor client: it sends its requests with `requests` and `urllib3`, which Sync
provides. So there is one build only, and the file holds the adapter alone. The build still installs
the wheel of the project with the installer, which is why the tests keep the marker.
"""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import pytest
import requests
from packaging.requirements import Requirement
from requests.adapters import HTTPAdapter

from infrahub_sync import (
    SchemaMappingField,
    SchemaMappingFilter,
    SchemaMappingModel,
    SchemaMappingTransform,
    SyncInstance,
)
from infrahub_sync import SyncAdapter as SyncAdapterBlock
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
    build_project,
    classes_of_unpacked_file,
    declaration_facts,
    origins_in_new_process,
    plan_fingerprint_of,
)

if TYPE_CHECKING:
    from infrahub_sync.adapter_files.build import BuiltAdapterFile
    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration

NAME = "aci"
PROJECT = ADAPTER_PROJECTS / NAME
PROJECT_MODULE = "infrahub_sync_aci.adapter"
SETTING_BLOCKS: tuple[dict[str, Any], ...] = (
    {},
    {"url": "https://apic.invalid", "api_endpoint": "api", "verify": False},
)
APIC_VARIABLES = ("CISCO_APIC_URL", "CISCO_APIC_USERNAME", "CISCO_APIC_PASSWORD", "CISCO_APIC_VERIFY")

ALLOWED_SETTINGS = ("api_endpoint", "password", "url", "username", "verify")
EXPECTED_DECLARATION_FACTS: dict[str, Any] = {
    "name": NAME,
    "roles": ("source",),
    "allowed_settings": ALLOWED_SETTINGS,
    "credential_setting_paths": ("username", "password"),
    "incremental_extraction": False,
    "rules": (),
    "credential_environment_hints": ("CISCO_APIC_URL", "CISCO_APIC_USERNAME", "CISCO_APIC_PASSWORD"),
    "request_error_modules": (),
}
"""The facts of `infrahub_sync/adapters/declarations/aci.adapter.json`, recorded before it was removed."""


def _assert_recorded_facts(declaration: AdapterFileDeclaration) -> None:
    """The declaration states the facts that the packaged declaration stated."""
    facts = declaration_facts(declaration, SETTING_BLOCKS)
    assert {fact: facts[fact] for fact in EXPECTED_DECLARATION_FACTS} == EXPECTED_DECLARATION_FACTS
    assert facts["credential_fields"].fixed == {"username": "username", "password": "password"}
    assert facts["credential_fields"].by_setting is None
    # One map for each block of `SETTING_BLOCKS`: the fixed fields do not depend on the settings.
    assert [dict(field_map.settings) for field_map in facts["credential_field_maps"]] == [
        {"username": "username", "password": "password"},
        {"username": "username", "password": "password"},
    ]
    capabilities = facts["capabilities"]
    assert capabilities.roles == frozenset({"source"})
    assert capabilities.allowed_settings == frozenset(ALLOWED_SETTINGS)
    assert capabilities.credential_setting_paths == ("username", "password")
    assert capabilities.incremental_extraction is False
    assert capabilities.supported_destination_write_operations == frozenset()
    assert capabilities.destination_schema_validation is False


def _source_declaration() -> AdapterFileDeclaration:
    """The source of the declaration, with the tag and the platform that the build gives a file with no compiled code."""
    document = json.loads((PROJECT / DECLARATION_FILE_NAME).read_bytes())
    document.setdefault("python_tag", PURE_PYTHON_TAG)
    document.setdefault("platform", PURE_PLATFORM)
    return parse_declaration(json.dumps(document).encode())


# --- Tests that read the repository only ---------------------------------------------------------


def test_the_sync_package_has_no_aci_module_and_no_aci_declaration() -> None:
    """The module and the packaged declaration left the Sync package; the shared helpers stayed.

    The adapter imports `references` and `utils` of `infrahub_sync.adapters` by their full names, and
    Sync still provides `requests` and `urllib3`, so the file holds the adapter alone.
    """
    project = (PROJECT / "infrahub_sync_aci" / "adapter.py").read_text(encoding="utf-8")

    assert not (PACKAGED_ADAPTERS / f"{NAME}.py").exists()
    assert not (PACKAGED_DECLARATIONS / f"{NAME}.adapter.json").exists()
    assert PackagedDeclarationSource().get(NAME) is None
    assert "\nfrom ." not in project
    for helper in ("references", "utils"):
        assert f"from infrahub_sync.adapters.{helper} import " in project
        assert (PACKAGED_ADAPTERS / f"{helper}.py").is_file()
    provided = {library.name for library in packaged_provided_libraries().libraries}
    assert {"requests", "urllib3"} <= provided


def test_the_source_declaration_states_the_recorded_facts() -> None:
    """Allowed settings, credential settings and fields, incremental extraction, rules, hints, error modules."""
    _assert_recorded_facts(_source_declaration())


def test_the_source_declaration_names_the_classes_of_the_project() -> None:
    """`entry` names the package of the project, and the declaration supports this Sync version."""
    source = _source_declaration()

    assert source.entry.adapter == f"{PROJECT_MODULE}:AciAdapter"
    assert source.entry.model == f"{PROJECT_MODULE}:AciModel"
    assert check_sync_versions(source, packaged_provided_libraries().sync_version) == ()


def test_the_project_states_the_version_of_its_declaration_and_no_vendor_client() -> None:
    """One version, one range of Sync versions, and no requirement other than Sync."""
    tomllib = pytest.importorskip("tomllib", reason="reading a pyproject.toml needs Python 3.11")
    project = tomllib.loads((PROJECT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    source = _source_declaration()
    requirements = {requirement.name: requirement for requirement in map(Requirement, project["dependencies"])}

    assert project["name"] == "infrahub-sync-aci"
    assert project["version"] == source.version
    assert sorted(requirements) == ["infrahub-sync"]
    assert str(requirements["infrahub-sync"].specifier) == str(Requirement(f"x{source.sync_versions}").specifier)


def test_the_sync_project_does_not_name_the_adapter_project() -> None:
    """The adapter project is no member of a workspace of the Sync project, and is not in its lock."""
    assert "infrahub-sync-aci" not in (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "infrahub-sync-aci" not in (REPOSITORY_ROOT / "uv.lock").read_text(encoding="utf-8")
    assert "[tool.uv.workspace]" not in (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")


# --- Tests that build the adapter file -----------------------------------------------------------


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> BuiltAdapterFile:
    """The adapter file of the project, built once with the provided libraries of this Sync release."""
    return build_project(NAME, tmp_path_factory.mktemp("aci-built"))


@pytest.fixture(scope="module")
def unpacked(built: BuiltAdapterFile, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The directory that the adapter file is unpacked into, as the worker unpacks it."""
    directory = tmp_path_factory.mktemp("aci-unpacked") / "file"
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
    assert built.path.name == "aci-1.0.0-py3-any.adapter.zip"
    assert check_sync_versions(declaration, provided.sync_version) == ()
    for machine in ("x86_64", "aarch64"):
        assert check_libraries(view, declaration, provided, target_of(provided, machine)) == ()


@pytest.mark.network
def test_the_file_holds_the_adapter_alone(built: BuiltAdapterFile) -> None:
    """Sync provides every library that the adapter imports, so the file carries no other distribution."""
    view = read_archive(built.path, DEFAULT_ARCHIVE_LIMITS)
    carried = sorted(distribution.name for distribution in view.distributions)
    top_level = sorted({member.split("/", 1)[0] for member in view.members if "/" in member})

    assert carried == ["infrahub-sync-aci"]
    assert top_level == ["infrahub_sync_aci", "infrahub_sync_aci-1.0.0.dist-info"]


@pytest.mark.network
def test_the_file_states_the_requirements_of_the_project_and_no_path(built: BuiltAdapterFile) -> None:
    """The path of the Sync checkout that development uses is in no member of the file."""
    with zipfile.ZipFile(built.path) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    metadata = members["infrahub_sync_aci-1.0.0.dist-info/METADATA"].decode()
    requires = sorted(line.removeprefix("Requires-Dist: ") for line in metadata.splitlines() if "Requires-Dist" in line)

    # The build process writes each requirement of `pyproject.toml` as the project states it.
    assert requires == ["infrahub-sync>=3.0.0a1,<4"]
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

    expected = (unpacked / "infrahub_sync_aci" / "adapter.py").resolve()
    assert origins == dict.fromkeys(entries, (expected, True))
    assert REPOSITORY_ROOT not in expected.parents


# --- The plan from recorded data (SC-002) --------------------------------------------------------

ORDER = ["OrganizationCustomer", "DcimPhysicalDevice", "DcimPhysicalInterface"]
APIC_URL = "https://apic.invalid"
LOGIN_PATH = "/api/aaaLogin.json"
NODES_PATH = "/api/class/fabricNode.json"

EXPECTED_FINGERPRINT = "f5d33c9858ba9a9f04c382a9aa951ed8a6dd0f2e24d3f91f3d896f9245678835"
"""The plan fingerprint (ADR 0007) of the recorded data, recorded from the module of the Sync package.

The module `infrahub_sync/adapters/aci.py` gave this value. The adapter file must keep giving it once
the module is removed.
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
    ("create", "OrganizationCustomer", "green", "", "", "", '{"customer_id": "CUST-GREEN"}', "", "", ""),
    (
        "update",
        "DcimPhysicalDevice",
        "leaf-101",
        "",
        "",
        '{"serial": "OLD-SERIAL"}',
        '{"serial": "SN-101"}',
        "",
        "",
        "",
    ),
    ("create", "DcimPhysicalDevice", "leaf-102", "", "", "", '{"role": "leaf", "serial": "SN-102"}', "", "", ""),
    ("create", "DcimPhysicalInterface", "leaf-101__eth1/1", "", "", "", '{"description": "uplink"}', "", "", ""),
    ("create", "DcimPhysicalInterface", "leaf-101__eth1/2", "", "", "", '{"description": ""}', "", "", ""),
    ("create", "DcimPhysicalInterface", "leaf-102__eth1/1", "", "", "", '{"description": "server"}', "", "", ""),
)
EXPECTED_ROWS = tuple(dict(zip(_ROW_COLUMNS, values, strict=True)) for values in _EXPECTED_ROW_VALUES)
"""The rows of the plan of the recorded data, recorded from the module of the Sync package.

The filters left out the tenant `infra` and the node `spine-201`, which is not active. The tenant
`blue` is the same on both sides, so it has no row. Each interface names its device by the name that
`aci_device_name` gave, and the interface of node 999, whose device the source lacks, has no row.
"""
EXPECTED_REQUESTS = [
    ("POST", LOGIN_PATH),
    ("GET", NODES_PATH),
    ("GET", "/api/class/fvTenant.json"),
    ("GET", NODES_PATH),
    ("GET", "/api/class/l1PhysIf.json"),
]
"""The requests in the order the adapter sends them: the login, the mapping of the devices that the
constructor builds, then one read for each element of `ORDER`."""
EXPECTED_DEVICE_MAPPING = {"101": "leaf-101", "102": "leaf-102", "201": "spine-201"}


def answer_apic(monkeypatch: pytest.MonkeyPatch, responses: dict[str, Any]) -> list[tuple[str, str]]:
    """Make each HTTP request of the adapter return the recorded JSON response of its URL path.

    `answer_requests` of the harness refuses every method other than GET, and the client of the
    adapter logs in with `POST /api/aaaLogin.json` before its first read. This function is the same
    stand-in for the transport of `requests`, and allows that one POST. Any other POST, a GET of the
    login path, and a path with no recorded response fail the test, so the adapter cannot reach a
    real service. The value returned is the list that each requested method and path is added to.

    The client of the adapter runs as it is, with its login, its session and its retry settings.
    """
    requested: list[tuple[str, str]] = []

    def send(_self: HTTPAdapter, request: requests.PreparedRequest, **_options: Any) -> requests.Response:  # noqa: ANN401
        path = urlsplit(str(request.url)).path
        method = str(request.method)
        requested.append((method, path))
        expected_method = "POST" if path == LOGIN_PATH else "GET"
        if method != expected_method or path not in responses:
            pytest.fail(f"the adapter sent {method} {request.url}, which has no recorded response")
        response = requests.Response()
        response.status_code = 200
        response.headers["Content-Type"] = "application/json"
        response._content = json.dumps(responses[path]).encode()
        response.url = str(request.url)
        response.request = request
        return response

    monkeypatch.setattr(HTTPAdapter, "send", send)
    return requested


def _destination_schema() -> dict[str, Any]:
    """The destination schema record of the three kinds of the recorded plan."""

    def attribute(*, optional: bool = False) -> dict[str, Any]:
        return {"kind": "Text", "optional": optional, "default_value": None, "unique": False, "read_only": False}

    def relationship(peer: str) -> dict[str, Any]:
        return {"peer": peer, "cardinality": "one", "optional": False, "kind": "Attribute", "read_only": False}

    return {
        "OrganizationCustomer": {
            "human_friendly_id": ["name__value"],
            "uniqueness_constraints": [],
            "attributes": {"name": attribute(), "customer_id": attribute(optional=True)},
            "relationships": {},
        },
        "DcimPhysicalDevice": {
            "human_friendly_id": ["name__value"],
            "uniqueness_constraints": [],
            "attributes": {
                "name": attribute(),
                "serial": attribute(optional=True),
                "role": attribute(optional=True),
            },
            "relationships": {},
        },
        "DcimPhysicalInterface": {
            "human_friendly_id": ["device__name__value", "name__value"],
            "uniqueness_constraints": [],
            "attributes": {"name": attribute(), "description": attribute(optional=True)},
            "relationships": {"device": relationship("DcimPhysicalDevice")},
        },
    }


def _configuration() -> SyncInstance:
    """A configuration with what the ACI example uses: filters, transforms, and a reference by device name.

    The interface names its device through the Jinja filter `aci_device_name` of `AciModel`, which
    reads the mapping of node IDs to device names that `AciAdapter` builds in its constructor.
    """

    def field(name: str, mapping: str, *, reference: str | None = None) -> SchemaMappingField:
        return SchemaMappingField(name=name, mapping=mapping, reference=reference)

    return SyncInstance(
        name="aci-project-parity",
        directory=".",
        # An account that is not a secret: no request leaves the process (see `answer_apic`).
        source=SyncAdapterBlock(
            name=NAME,
            settings={"url": APIC_URL, "username": "recorded", "password": "recorded-responses-only", "verify": True},
        ),
        destination=SyncAdapterBlock(name="infrahub", settings={"url": "https://infrahub.invalid"}),
        order=list(ORDER),
        schema_mapping=[
            SchemaMappingModel(
                name="OrganizationCustomer",
                mapping="class/fvTenant.json",
                identifiers=["name"],
                fields=[field("name", "fvTenant.attributes.name"), field("customer_id", "customer_id")],
                filters=[SchemaMappingFilter(field="fvTenant.attributes.name", operation="not in", value=["infra"])],
                transforms=[
                    SchemaMappingTransform(
                        field="customer_id", expression="CUST-{{ fvTenant.attributes.name.upper() }}"
                    )
                ],
            ),
            SchemaMappingModel(
                name="DcimPhysicalDevice",
                mapping="class/fabricNode.json",
                identifiers=["name"],
                fields=[
                    field("name", "fabricNode.attributes.name"),
                    field("serial", "fabricNode.attributes.serial"),
                    field("role", "fabricNode.attributes.role"),
                ],
                filters=[SchemaMappingFilter(field="fabricNode.attributes.fabricSt", operation="==", value="active")],
            ),
            SchemaMappingModel(
                name="DcimPhysicalInterface",
                mapping="class/l1PhysIf.json",
                identifiers=["device", "name"],
                fields=[
                    field("name", "l1PhysIf.attributes.id"),
                    field("device", "l1PhysIf.attributes.dn", reference="DcimPhysicalDevice"),
                    field("description", "l1PhysIf.attributes.descr"),
                ],
                transforms=[
                    SchemaMappingTransform(
                        field="device",
                        expression=(
                            "{{ l1PhysIf.attributes.dn.split('/')[2].replace('node-', '') | aci_device_name }}"
                        ),
                    )
                ],
            ),
        ],
    )


def _recorded_responses() -> dict[str, Any]:
    """The responses of the APIC REST API, by the path of the URL.

    - The login response states the refresh timeout that the client reads.
    - The tenant `infra` and the node `spine-201` (not active) are left out by a filter.
    - The interface of node 999 names a device that the source does not return, so the plan has the
      outcome of a required peer that is not found.
    - A `fabricNode` record states its ID in its nested attributes, and the other records have no ID.
    """

    def node(node_id: str, name: str, serial: str, role: str, state: str = "active") -> dict[str, Any]:
        attributes = {"id": node_id, "name": name, "serial": serial, "role": role, "fabricSt": state}
        return {"fabricNode": {"attributes": {**attributes, "dn": f"topology/pod-1/node-{node_id}"}}}

    def interface(node_id: str, name: str, description: str) -> dict[str, Any]:
        dn = f"topology/pod-1/node-{node_id}/sys/phys-[{name}]"
        return {"l1PhysIf": {"attributes": {"id": name, "dn": dn, "descr": description}}}

    def tenant(name: str) -> dict[str, Any]:
        return {"fvTenant": {"attributes": {"name": name, "descr": ""}}}

    def page(records: list[dict[str, Any]]) -> dict[str, Any]:
        return {"totalCount": str(len(records)), "imdata": records}

    return {
        LOGIN_PATH: page([{"aaaLogin": {"attributes": {"token": "recorded", "refreshTimeoutSeconds": "600"}}}]),
        "/api/class/fvTenant.json": page([tenant("infra"), tenant("blue"), tenant("green")]),
        NODES_PATH: page(
            [
                node("101", "leaf-101", "SN-101", "leaf"),
                node("102", "leaf-102", "SN-102", "leaf"),
                node("201", "spine-201", "SN-201", "spine", state="inactive"),
            ]
        ),
        "/api/class/l1PhysIf.json": page(
            [
                interface("101", "eth1/1", "uplink"),
                interface("101", "eth1/2", ""),
                interface("102", "eth1/1", "server"),
                interface("999", "eth1/1", "no such node"),
            ]
        ),
    }


def _destination_nodes() -> dict[str, list[dict[str, Any]]]:
    """The nodes that Infrahub holds: one to update, one that is the same, one that the source lacks."""
    return {
        "OrganizationCustomer": [
            {"local_id": "customer-blue", "name": "blue", "customer_id": "CUST-BLUE"},
            {"local_id": "customer-red", "name": "red", "customer_id": "CUST-RED"},
        ],
        "DcimPhysicalDevice": [
            {"local_id": "device-101", "name": "leaf-101", "serial": "OLD-SERIAL", "role": "leaf"},
        ],
    }


@pytest.mark.network
def test_the_plan_from_recorded_data_is_the_recorded_plan_of_the_package_module(
    built: BuiltAdapterFile, unpacked: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SC-002 for ACI: the adapter file gives the plan rows and fingerprint that the module of the package gave.

    The plan comes from recorded responses of the APIC REST API and recorded nodes of the
    destination. The adapter class is built by its constructor, and its own client logs in and sends
    the requests; only the transport of `requests` is replaced.
    """
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)
    # The adapter reads these variables before its settings: none may come from another test.
    for variable in APIC_VARIABLES:
        monkeypatch.delenv(variable, raising=False)
    requested = answer_apic(monkeypatch, _recorded_responses())

    with classes_of_unpacked_file(unpacked, declaration.entry.adapter, declaration.entry.model) as (adapter, model):
        adapter_file = sys.modules[adapter.__module__].__file__
        assert adapter_file is not None
        assert unpacked.resolve() in Path(adapter_file).resolve().parents
        from_file = plan_fingerprint_of(
            adapter_class=adapter,
            model_base=model,
            configuration=_configuration(),
            destination_schema=_destination_schema(),
            destination_nodes=_destination_nodes(),
            cache_directory=tmp_path / "file",
            monkeypatch=monkeypatch,
        )
        mapping_of_file = dict(model._device_mapping)  # ty: ignore[unresolved-attribute]
    assert PROJECT_MODULE not in sys.modules

    assert from_file.source_class.__module__ == PROJECT_MODULE
    assert from_file.fingerprint == EXPECTED_FINGERPRINT
    assert from_file.rows == EXPECTED_ROWS
    # The constructor built the mapping of the devices from its own request.
    assert mapping_of_file == EXPECTED_DEVICE_MAPPING
    assert requested == EXPECTED_REQUESTS
    assert {path for _, path in requested} == set(_recorded_responses())
