"""The Slurp'it adapter file gives the plan that the Slurp'it module of the Sync package gave (spec 031, SC-002).

The module `infrahub_sync/adapters/slurpitsync.py`, its packaged declaration and the extra `slurpit`
of the root `pyproject.toml` left the Sync package with task T070. Before they left, these tests
compared the module and the adapter file of the project `adapters/slurpitsync/`. The values that the
module gave are now literal: the plan rows, the plan fingerprint, the requests and the facts of the
declaration.

Sync does not provide the Slurp'it client, so the environment of these tests cannot import the module
`slurpit`, and the adapter file always carries the client. The plan is built in a new Python process
that has the unpacked file appended to its import path. There, the client of the file is the client
that is imported.

The first tests read files of the repository only and run in the unit tier. The tests marked
`network` build the adapter file of the project, for which the installer reads the package index for
`slurpit-sdk`. Run them with:

    uv run pytest -m network tests/adapters_parity/test_slurpitsync_project.py
"""

from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
import json
import subprocess  # noqa: S404 - an argument list for `sys.executable`, with no shell
import sys
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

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
    build_project,
    declaration_facts,
    origins_in_new_process,
    plan_fingerprint_of,
)

if TYPE_CHECKING:
    from infrahub_sync.adapter_files.build import BuiltAdapterFile
    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration

NAME = "slurpitsync"
VENDOR_CLIENT = "slurpit-sdk"
VENDOR_MODULE = "slurpit"
# `slurpit-sdk` requires `python-toon` (module `toon`), which Sync does not provide either.
CARRIED_WITH_THE_CLIENT = "python-toon"
CARRIED_MODULES = {"infrahub_sync_slurpitsync", VENDOR_MODULE, "toon"}
# `slurpit-sdk` also requires these two, and Sync provides them.
PROVIDED_FOR_THE_CLIENT = ("httpx", "python-dotenv")
PROJECT = ADAPTER_PROJECTS / NAME
PROJECT_MODULE = "infrahub_sync_slurpitsync.adapter"
SETTING_BLOCKS: tuple[dict[str, Any], ...] = ({}, {"url": "https://slurpit.invalid", "verify_ssl": False})
VENDOR_CLIENT_RANGE = "<0.10,>=0.9.52"
ALLOWED_SETTINGS = ("api_key", "token", "url", "verify_ssl")

EXPECTED_DECLARATION_FACTS: dict[str, Any] = {
    "name": NAME,
    "roles": ("source",),
    "allowed_settings": ALLOWED_SETTINGS,
    "credential_setting_paths": ("api_key", "token"),
    "incremental_extraction": False,
    "rules": (),
    "credential_environment_hints": (),
    "request_error_modules": (),
}
"""The facts of `infrahub_sync/adapters/declarations/slurpitsync.adapter.json`, recorded before it was removed."""


def _assert_recorded_facts(declaration: AdapterFileDeclaration) -> None:
    """The declaration states the facts that the packaged declaration stated."""
    facts = declaration_facts(declaration, SETTING_BLOCKS)
    assert {fact: facts[fact] for fact in EXPECTED_DECLARATION_FACTS} == EXPECTED_DECLARATION_FACTS
    # The stored field `token` fills the setting `api_key`; the setting `token` has no stored field.
    assert facts["credential_fields"].fixed == {"api_key": "token"}
    assert facts["credential_fields"].by_setting is None
    # One map for each block of `SETTING_BLOCKS`: the fixed fields do not depend on the settings.
    assert [dict(field_map.settings) for field_map in facts["credential_field_maps"]] == [{"api_key": "token"}] * 2
    capabilities = facts["capabilities"]
    assert capabilities.roles == frozenset({"source"})
    assert capabilities.allowed_settings == frozenset(ALLOWED_SETTINGS)
    assert capabilities.credential_setting_paths == ("api_key", "token")
    assert capabilities.incremental_extraction is False
    assert capabilities.supported_destination_write_operations == frozenset()
    assert capabilities.destination_schema_validation is False


def _source_declaration() -> AdapterFileDeclaration:
    """The source of the declaration, with the tag and the platform that the build gives a file with no compiled code."""
    document = json.loads((PROJECT / DECLARATION_FILE_NAME).read_bytes())
    document.setdefault("python_tag", PURE_PYTHON_TAG)
    document.setdefault("platform", PURE_PLATFORM)
    return parse_declaration(json.dumps(document).encode())


def _requirements(pyproject: Path, table: str) -> dict[str, Requirement]:
    """The requirements that one list of a `pyproject.toml` states, by name."""
    tomllib = pytest.importorskip("tomllib", reason="reading a pyproject.toml needs Python 3.11")
    document = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    items = (
        document["project"]["dependencies"]
        if table == "dependencies"
        else document["project"]["optional-dependencies"][table]
    )
    return {requirement.name: requirement for requirement in map(Requirement, items)}


# --- Tests that read the repository only ---------------------------------------------------------


def test_the_sync_package_has_no_slurpit_module_no_slurpit_declaration_and_no_vendor_client() -> None:
    """The module, the packaged declaration and the extra `slurpit` left the Sync package; the helper stayed.

    The adapter imports `utils` of `infrahub_sync.adapters` by its full name. No extra and no
    dependency of the root `pyproject.toml` names `slurpit-sdk`, and `[tool.uv]` states no conflict.
    """
    tomllib = pytest.importorskip("tomllib", reason="reading a pyproject.toml needs Python 3.11")
    document = tomllib.loads((REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = document["project"]
    requirements = [
        *project["dependencies"],
        *(item for items in project["optional-dependencies"].values() for item in items),
    ]
    source = (PROJECT / "infrahub_sync_slurpitsync" / "adapter.py").read_text(encoding="utf-8")

    assert not (PACKAGED_ADAPTERS / f"{NAME}.py").exists()
    assert not (PACKAGED_DECLARATIONS / f"{NAME}.adapter.json").exists()
    assert PackagedDeclarationSource().get(NAME) is None
    assert "slurpit" not in project["optional-dependencies"]
    assert VENDOR_CLIENT not in {Requirement(item).name for item in requirements}
    assert "conflicts" not in document["tool"]["uv"]
    assert "\nfrom ." not in source
    assert "from infrahub_sync.adapters.utils import build_mapping, get_value" in source
    assert (PACKAGED_ADAPTERS / "utils.py").is_file()


def test_the_source_declaration_states_the_recorded_facts() -> None:
    """Allowed settings, credential settings and fields, incremental extraction, rules, hints, error modules."""
    _assert_recorded_facts(_source_declaration())


def test_the_source_declaration_names_the_classes_of_the_project() -> None:
    """`entry` names the package of the project, and the declaration supports this Sync version."""
    source = _source_declaration()

    assert source.entry.adapter == f"{PROJECT_MODULE}:SlurpitsyncAdapter"
    assert source.entry.model == f"{PROJECT_MODULE}:SlurpitsyncModel"
    assert check_sync_versions(source, packaged_provided_libraries().sync_version) == ()


def test_the_project_states_the_version_of_its_declaration_and_the_range_of_the_vendor_client() -> None:
    """One version, one range of Sync versions, and the range of `slurpit-sdk` that the extra `slurpit` had."""
    tomllib = pytest.importorskip("tomllib", reason="reading a pyproject.toml needs Python 3.11")
    project = tomllib.loads((PROJECT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    source = _source_declaration()
    requirements = _requirements(PROJECT / "pyproject.toml", "dependencies")

    assert project["name"] == "infrahub-sync-slurpitsync"
    assert project["version"] == source.version
    assert sorted(requirements) == ["infrahub-sync", VENDOR_CLIENT]
    assert str(requirements["infrahub-sync"].specifier) == str(Requirement(f"x{source.sync_versions}").specifier)
    assert str(requirements[VENDOR_CLIENT].specifier) == VENDOR_CLIENT_RANGE


def test_sync_provides_what_the_client_requires_apart_from_what_the_file_carries() -> None:
    """Sync provides `httpx` and `python-dotenv`, and neither `slurpit-sdk` nor `python-toon`."""
    provided = {canonicalize_name(library.name) for library in packaged_provided_libraries().libraries}

    assert set(PROVIDED_FOR_THE_CLIENT) <= provided
    assert not {VENDOR_CLIENT, CARRIED_WITH_THE_CLIENT} & provided


def test_the_sync_project_does_not_name_the_adapter_project() -> None:
    """The adapter project is no member of a workspace of the Sync project, and is not in its lock."""
    assert "infrahub-sync-slurpitsync" not in (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "infrahub-sync-slurpitsync" not in (REPOSITORY_ROOT / "uv.lock").read_text(encoding="utf-8")
    assert "[tool.uv.workspace]" not in (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")


# --- Tests that build the adapter file -----------------------------------------------------------


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> BuiltAdapterFile:
    """The adapter file of the project, built once with the provided libraries of this Sync release."""
    return build_project(NAME, tmp_path_factory.mktemp("slurpitsync-built"))


@pytest.fixture(scope="module")
def unpacked(built: BuiltAdapterFile, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The directory that the adapter file is unpacked into, as the worker unpacks it."""
    directory = tmp_path_factory.mktemp("slurpitsync-unpacked") / "file"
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
    assert built.path.name == "slurpitsync-1.0.0-py3-any.adapter.zip"
    # The environment of the test has no client: the classes of the file can only use the client of the file.
    assert importlib.util.find_spec(VENDOR_MODULE) is None
    assert check_sync_versions(declaration, provided.sync_version) == ()
    for machine in ("x86_64", "aarch64"):
        assert check_libraries(view, declaration, provided, target_of(provided, machine)) == ()


@pytest.mark.network
def test_the_file_carries_the_vendor_client_and_nothing_that_sync_provides(built: BuiltAdapterFile) -> None:
    """The file holds the adapter, `slurpit-sdk` and `python-toon`; `httpx` and `python-dotenv` stay out."""
    view = read_archive(built.path, DEFAULT_ARCHIVE_LIMITS)
    # The `METADATA` of the client spells its name `slurpit_sdk`; names are compared in the normalized form.
    carried = sorted(canonicalize_name(distribution.name or "") for distribution in view.distributions)
    top_level = {member.split("/", 1)[0] for member in view.members if "/" in member}
    provided = {canonicalize_name(library.name) for library in packaged_provided_libraries().libraries}

    assert carried == ["infrahub-sync-slurpitsync", CARRIED_WITH_THE_CLIENT, VENDOR_CLIENT]
    assert not set(carried) & provided
    assert {name for name in top_level if not name.endswith(".dist-info")} == CARRIED_MODULES
    assert len({name for name in top_level if name.endswith(".dist-info")}) == len(carried)
    # No console script of a carried library (`toon`) and no code that runs at interpreter start.
    assert not any(member.startswith("bin/") or member.endswith(".pth") for member in view.members)


@pytest.mark.network
def test_the_file_states_the_requirements_of_the_project_and_no_path(built: BuiltAdapterFile) -> None:
    """The path of the Sync checkout that development uses is in no member of the file."""
    with zipfile.ZipFile(built.path) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    metadata = members["infrahub_sync_slurpitsync-1.0.0.dist-info/METADATA"].decode()
    requires = sorted(line.removeprefix("Requires-Dist: ") for line in metadata.splitlines() if "Requires-Dist" in line)

    # The build process writes each requirement of `pyproject.toml` as the project states it.
    assert requires == ["infrahub-sync>=3.0.0a1,<4", "slurpit-sdk>=0.9.52,<0.10"]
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

    expected = (unpacked / "infrahub_sync_slurpitsync" / "adapter.py").resolve()
    assert origins == dict.fromkeys(entries, (expected, True))
    assert REPOSITORY_ROOT not in expected.parents


# --- The plan from fake Slurp'it data ------------------------------------------------------------

ORDER = ["OrganizationManufacturer", "LocationSite", "DcimDevice", "IpamPrefix", "IpamIPAddress"]
SLURPIT_URL = "https://slurpit.invalid"
ROUTING_TABLE_PLANNING = 11
INTERFACES_PLANNING = 12

# The program of the new process. The repository root gives the package `tests`; the unpacked file
# is appended, as the worker appends it, so a module of Sync or of a provided library is found first.
_PLANS_PROGRAM = """
import json
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
sys.path.append(sys.argv[2])
from tests.adapters_parity import test_slurpitsync_project as parity

print(json.dumps(parity.plans_in_this_process(Path(sys.argv[2]), Path(sys.argv[3])), default=str))
"""


def _destination_schema() -> dict[str, Any]:
    """The destination schema record of the five kinds of the plan."""

    def attribute(kind: str = "Text", *, optional: bool = False) -> dict[str, Any]:
        return {"kind": kind, "optional": optional, "default_value": None, "unique": False, "read_only": False}

    def relationship(peer: str, *, optional: bool) -> dict[str, Any]:
        return {"peer": peer, "cardinality": "one", "optional": optional, "kind": "Attribute", "read_only": False}

    def kind(attributes: dict[str, Any], relationships: dict[str, Any] | None = None) -> dict[str, Any]:
        return {
            "human_friendly_id": [f"{next(iter(attributes))}__value"],
            "uniqueness_constraints": [],
            "attributes": attributes,
            "relationships": relationships or {},
        }

    return {
        "OrganizationManufacturer": kind({"name": attribute()}),
        "LocationSite": kind({"name": attribute(), "description": attribute(optional=True)}),
        "DcimDevice": kind(
            {"name": attribute(), "serial": attribute(optional=True)},
            {"site": relationship("LocationSite", optional=False)},
        ),
        "IpamPrefix": kind({"prefix": attribute("IPNetwork")}),
        "IpamIPAddress": kind({"address": attribute("IPHost")}, {"prefix": relationship("IpamPrefix", optional=True)}),
    }


def _configuration() -> SyncInstance:
    """A configuration with each kind of Slurp'it mapping: a method of the adapter, a client call, a planning."""

    def field(name: str, mapping: str | None = None, *, reference: str | None = None) -> SchemaMappingField:
        return SchemaMappingField(name=name, mapping=mapping or name, reference=reference)

    def entry(kind: str, resource: str, identifier: str, fields: list[SchemaMappingField]) -> SchemaMappingModel:
        return SchemaMappingModel(name=kind, mapping=resource, identifiers=[identifier], fields=fields)

    return SyncInstance(
        name="slurpitsync-project-parity",
        directory=".",
        # An API key that is not a secret: no request leaves the process (see `_answer_httpx`).
        source=SyncAdapter(name=NAME, settings={"url": SLURPIT_URL, "api_key": "fake-data-only"}),
        destination=SyncAdapter(name="infrahub", settings={"url": "https://infrahub.invalid"}),
        order=list(ORDER),
        schema_mapping=[
            entry("OrganizationManufacturer", "unique_vendors", "name", [field("name", "brand")]),
            entry("LocationSite", "site.get_sites", "name", [field("name", "sitename"), field("description")]),
            entry(
                "DcimDevice",
                "device.get_devices",
                "name",
                [field("name", "hostname"), field("serial"), field("site", reference="LocationSite")],
            ),
            entry("IpamPrefix", "filter_networks", "prefix", [field("prefix", "normalized_prefix")]),
            entry(
                "IpamIPAddress",
                "filter_interfaces",
                "address",
                [field("address", "normalized_address"), field("prefix", reference="IpamPrefix")],
            ),
        ],
    )


def _site(source_id: int, name: str, description: str) -> dict[str, Any]:
    """One site, with every field that the model `Site` of the client requires."""
    return {
        "id": source_id,
        "sitename": name,
        "description": description,
        "street": "",
        "county": "",
        "state": "",
        "number": "",
        "zipcode": "",
        "city": "",
        "country": "",
        "phonenumber": 0,
        "status": 0,
        "longitude": "",
        "latitude": "",
    }


def _device(source_id: int, hostname: str, serial: str, site: str) -> dict[str, Any]:
    """One device, with every field that the model `Device` of the client requires."""
    return {
        "id": source_id,
        "hostname": hostname,
        "fqdn": f"{hostname}.example.invalid",
        "device_os": "ios",
        "disabled": 0,
        "port": 22,
        "brand": "Cisco",
        "device_type": "router",
        "serial": serial,
        "site": site,
    }


def _planning(source_id: int, slug: str) -> dict[str, Any]:
    """One planning, with every field that the model `Planning` of the client requires."""
    return {"id": source_id, "name": slug, "comment": "", "disabled": "0", "columns": [], "slug": slug}


def _fake_answers() -> dict[tuple[str, str, int | None], list[dict[str, Any]]]:
    """The answers of the fake Slurp'it API, by method, URL path and, for a planning search, planning.

    The device `edge-3` names a site that the source does not return, so it is left out. The address
    `192.0.2.9` is in no prefix, so it is kept without the relationship. The routing table has a
    host route and a default route, which the adapter ignores, and an interface has no address.
    """
    return {
        ("GET", "/api/devices", None): [
            _device(31, "edge-1", "SN-31", "paris"),
            _device(32, "edge-2", "", "lyon"),
            _device(33, "edge-3", "SN-33", "absent"),
        ],
        ("GET", "/api/sites", None): [_site(1, "paris", "Main site"), _site(2, "lyon", "")],
        ("GET", "/api/planning", None): [
            _planning(ROUTING_TABLE_PLANNING, "routing-table"),
            _planning(INTERFACES_PLANNING, "interfaces"),
        ],
        ("POST", "/api/planning/search", ROUTING_TABLE_PLANNING): [
            {"id": 51, "Network": "10.0.0.5", "Mask": "24", "Vrf": "default"},
            {"id": 52, "Network": "10.0.0.7/32", "Vrf": "default"},
            {"id": 53, "Network": "0.0.0.0/0", "Vrf": "default"},
        ],
        ("POST", "/api/planning/search", INTERFACES_PLANNING): [
            {"id": 61, "IP": "10.0.0.1/24"},
            {"id": 62, "IP": ["192.0.2.9"]},
            {"id": 63, "IP": ""},
        ],
    }


def _destination_nodes() -> dict[str, list[dict[str, Any]]]:
    """The nodes that Infrahub holds: one to update, one that is the same, one that the source lacks."""
    return {
        "OrganizationManufacturer": [{"local_id": "manufacturer-cisco", "name": "Cisco"}],
        "LocationSite": [
            {"local_id": "site-paris", "name": "paris", "description": "Old description"},
            {"local_id": "site-nice", "name": "nice", "description": "Not in Slurp'it"},
        ],
    }


def _answer_httpx(monkeypatch: pytest.MonkeyPatch) -> tuple[list[list[Any]], list[str]]:
    """Make each request of an asynchronous `httpx` client return the fake answer of its URL path.

    The Slurp'it client runs as it is: only the transport of `httpx` is replaced, for every client
    that the Slurp'it client builds. A request with no answer is refused, and its text is added to
    the second list, because the client of Slurp'it turns the error into one of its own. The first
    list gets the method, the path and the planning of each request. The client asks for pages of
    1000 rows until a page is shorter, so every answer is one page and a later page is empty.
    """
    answers = _fake_answers()
    requested: list[list[Any]] = []
    refused: list[str] = []

    async def handle(_self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:  # noqa: RUF029 - replaces a coroutine function
        path = request.url.path
        if request.method == "POST":
            query: dict[str, Any] = json.loads(request.content)
            planning = query.get("planning_id")
        else:
            query = dict(request.url.params)
            planning = None
        requested.append([request.method, path, planning])
        key = (request.method, path, planning)
        if request.url.host != httpx.URL(SLURPIT_URL).host or key not in answers:
            refused.append(f"{request.method} {request.url}")
            message = f"the adapter sent {request.method} {request.url}, which has no fake answer"
            raise AssertionError(message)
        rows = answers[key] if int(query.get("offset", 0)) == 0 else []
        return httpx.Response(200, json=rows, request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    return requested, refused


EXPECTED_FINGERPRINT = "9af1fab26b56987e87e50705339709b1aa8226400dafd4b571ce9efaee046358"
"""The plan fingerprint (ADR 0007) of the fake data, recorded from the module of the Sync package.

The module `infrahub_sync/adapters/slurpitsync.py` gave this value, with the client of the file, before
it was removed. The adapter file must keep giving it: the comparison "module equals file" ends with the
module.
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
    ("create", "DcimDevice", "edge-1", "", "", "", '{"serial": "SN-31", "site": "paris"}', "", "", ""),
    ("create", "DcimDevice", "edge-2", "", "", "", '{"serial": "", "site": "lyon"}', "", "", ""),
    ("create", "IpamPrefix", "10.0.0.0/24", "", "", "", "", "", "", ""),
    ("create", "IpamIPAddress", "10.0.0.1/24", "", "", "", '{"prefix": "10.0.0.0/24"}', "", "", ""),
    ("create", "IpamIPAddress", "192.0.2.9/32", "", "", "", '{"prefix": null}', "", "", ""),
)
EXPECTED_ROWS = [dict(zip(_ROW_COLUMNS, values, strict=True)) for values in _EXPECTED_ROW_VALUES]
"""The rows of the plan of the fake data, recorded from the module of the Sync package."""
EXPECTED_REQUESTS: list[list[Any]] = [
    ["GET", "/api/devices", None],
    ["GET", "/api/devices", None],
    ["GET", "/api/sites", None],
    ["GET", "/api/devices", None],
    ["GET", "/api/planning", None],
    ["POST", "/api/planning/search", ROUTING_TABLE_PLANNING],
    ["GET", "/api/planning", None],
    ["POST", "/api/planning/search", INTERFACES_PLANNING],
]
"""The requests in the order the client sends them, with the planning of each search, recorded from the
module of the Sync package: one read for each element of `ORDER`, where the manufacturers come from the
devices, and the plannings that the prefixes and the addresses search."""

# The rows of the plan, in the order of the plan: the action, the kind, the identifier of the source
# record and the new values. The manufacturer `Cisco` is the same on both sides and the site `nice`
# is in Infrahub only, so neither has a row. The device `edge-3` has none either: its site is absent.
EXPECTED_PLAN: list[list[Any]] = [
    ["update", "LocationSite", "paris", {"description": "Main site"}],
    ["create", "LocationSite", "lyon", {"description": ""}],
    ["create", "DcimDevice", "edge-1", {"serial": "SN-31", "site": "paris"}],
    ["create", "DcimDevice", "edge-2", {"serial": "", "site": "lyon"}],
    ["create", "IpamPrefix", "10.0.0.0/24", None],
    ["create", "IpamIPAddress", "10.0.0.1/24", {"prefix": "10.0.0.0/24"}],
    ["create", "IpamIPAddress", "192.0.2.9/32", {"prefix": None}],
]


def plans_in_this_process(unpacked: Path, cache_directory: Path) -> dict[str, Any]:
    """Build the plan from the adapter file, in this process.

    Called by `_PLANS_PROGRAM` in a new process whose import path ends with ``unpacked``. The value
    is what the test asserts on: where each module came from, the plan fingerprint, the rows of the
    plan, and the requests that the Slurp'it client sent.
    """
    root = unpacked.resolve()
    client = importlib.import_module(VENDOR_MODULE)
    from_file_module = importlib.import_module(PROJECT_MODULE)
    with pytest.MonkeyPatch.context() as monkeypatch:
        requested, refused = _answer_httpx(monkeypatch)
        plan = plan_fingerprint_of(
            adapter_class=from_file_module.SlurpitsyncAdapter,
            model_base=from_file_module.SlurpitsyncModel,
            configuration=_configuration(),
            destination_schema=_destination_schema(),
            destination_nodes=_destination_nodes(),
            cache_directory=cache_directory / "file",
            monkeypatch=monkeypatch,
        )
    return {
        "plan": {
            "fingerprint": plan.fingerprint,
            "rows": list(plan.rows),
            "source_module": plan.source_class.__module__,
            "requested": list(requested),
        },
        "refused": refused,
        "one_client": from_file_module.slurpit is client,
        "client_version": importlib.metadata.version(VENDOR_CLIENT),
        "packaged_module_exists": importlib.util.find_spec("infrahub_sync.adapters.slurpitsync") is not None,
        "origins": {
            VENDOR_MODULE: str(client.__file__),
            "toon": str(importlib.import_module("toon").__file__),
            PROJECT_MODULE: str(from_file_module.__file__),
        },
        "unpacked": str(root),
    }


@pytest.mark.network
def test_the_adapter_of_the_file_builds_a_plan_with_the_client_of_the_file(unpacked: Path, tmp_path: Path) -> None:
    """The adapter loads from its file and builds a plan from fake Slurp'it data, in a new process.

    The new process has the unpacked file appended to its import path, and this environment has no
    module `slurpit`, so the Slurp'it client that runs is the one that the file carries. The adapter
    is built by its constructor, and the client itself sends the requests; only the transport of
    `httpx` is replaced. The plan fingerprint (ADR 0007), the rows and the requests are the ones that
    the module of the Sync package gave.
    """
    assert importlib.util.find_spec(VENDOR_MODULE) is None, "this environment has a Slurp'it client of its own"

    completed = subprocess.run(  # noqa: S603 - an argument list, with no shell
        [sys.executable, "-I", "-B", "-c", _PLANS_PROGRAM, str(REPOSITORY_ROOT), str(unpacked), str(tmp_path)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout.splitlines()[-1])
    root = unpacked.resolve()
    origins = {name: Path(origin).resolve() for name, origin in result["origins"].items()}
    from_file = result["plan"]

    # Where the code came from.
    assert Path(result["unpacked"]) == root
    for name in (VENDOR_MODULE, "toon", PROJECT_MODULE):
        assert root in origins[name].parents, name
    assert origins[PROJECT_MODULE] == root / "infrahub_sync_slurpitsync" / "adapter.py"
    assert result["one_client"]
    assert not result["packaged_module_exists"]
    assert from_file["source_module"] == PROJECT_MODULE

    # The plan of the file.
    assert result["refused"] == []
    planned = [
        [row["action"], row["resource"], row["source_id"], json.loads(row["new_value"] or "null")]
        for row in from_file["rows"]
    ]
    assert planned == EXPECTED_PLAN
    assert "edge-3" not in {row["source_id"] for row in from_file["rows"]}
    assert ["GET", "/api/devices", None] in from_file["requested"]
    assert ["GET", "/api/sites", None] in from_file["requested"]
    assert ["POST", "/api/planning/search", ROUTING_TABLE_PLANNING] in from_file["requested"]
    assert ["POST", "/api/planning/search", INTERFACES_PLANNING] in from_file["requested"]

    # The values that the module of the Sync package gave, recorded.
    assert from_file["fingerprint"] == EXPECTED_FINGERPRINT
    assert from_file["rows"] == EXPECTED_ROWS
    assert from_file["requested"] == EXPECTED_REQUESTS
