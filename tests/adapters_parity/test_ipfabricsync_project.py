"""The IP Fabric adapter file loads and gives the plan that the IP Fabric module of the Sync package gave (spec 031, SC-002).

The module `infrahub_sync/adapters/ipfabricsync.py`, its packaged declaration and the extra `ipfabric`
of the root `pyproject.toml` left the Sync package with task T072. Before they left, the first tests
compared the module and the project `adapters/ipfabricsync/`. The values that the module gave are now
literal: the plan rows, the plan fingerprint, the problems, the tables read and the facts of the
declaration. The first tests read files of the repository only and run in the unit tier.

This adapter differs from the others in three ways (research R23):

- The environment of the tests has no `ipfabric`, so no test here imports the adapter outside its
  file. The plan literals were recorded with `plan_of_classes`, for the module of the Sync package
  and for the module of the project, in the environment of `adapters/ipfabricsync/`, which has
  `ipfabric`; both gave the same values.
- The file carries compiled libraries, so it is built for one platform, and only a Linux computer
  with the processor type and the Python version of the file can import it. On another computer the
  tests that import the file are skipped, and `plan_of_unpacked_file` is run in a container instead.
- `urllib3-future`, a requirement of the vendor client, must be installed without the module
  `urllib3`. The `uv.lock` of the project records that wheel, with its SHA-256, from the package
  index of the project of `urllib3-future`. The project cannot name that index for the build
  (FR-066): the caller names it as an additional index, as CI and the image stage do (FR-082).

The tests marked `network` build the adapter file with the one build code (FR-081), for which the
download step reads the public package index and that second index.
Run them with:

    uv run pytest -m network tests/adapters_parity/test_ipfabricsync_project.py
"""

from __future__ import annotations

import importlib
import importlib.metadata
import io
import json
import os
import platform as host_platform
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncInstance
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, read_archive, unpack
from infrahub_sync.adapter_files.build import AdapterBuildError, build_adapter_file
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
    RecordedPlan,
    build_project,
    classes_of_unpacked_file,
    declaration_facts,
    origins_in_new_process,
    plan_fingerprint_of,
)

if TYPE_CHECKING:
    from diffsync import DiffSyncModel

    from infrahub_sync.adapter_files.build import BuiltAdapterFile
    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration

NAME = "ipfabricsync"
VENDOR_CLIENT = "ipfabric"
DISTRIBUTION = "infrahub-sync-ipfabricsync"
PACKAGE = "infrahub_sync_ipfabricsync"
PROJECT = ADAPTER_PROJECTS / NAME
PROJECT_MODULE = f"{PACKAGE}.adapter"
PLATFORMS = ("linux_x86_64", "linux_aarch64")
ISOLATION_INDEX = "https://jawah.github.io/urllib3.future/isolation/simple/"
BUILD_TABLE = "[tool.infrahub-sync.adapter-build]"
# The libraries of the file that hold compiled code (research R23).
COMPILED_LIBRARIES = {"cachebox", "jh2", "qh3"}
# The module with compiled code of each of them.
COMPILED_MODULES = ("cachebox._core", "jh2._hazmat", "qh3._hazmat")
# The libraries that the file must carry for the vendor client to send a request.
CLIENT_LIBRARIES = {VENDOR_CLIENT, "niquests", "urllib3-future", "wassima", *COMPILED_LIBRARIES}
SETTINGS_BLOCKS = ({}, {"base_url": "https://ipfabric.invalid", "verify_ssl": False})
VENDOR_CLIENT_RANGE = "<9,>=8.0"
ALLOWED_SETTINGS = ("auth", "base_url", "verify_ssl")

EXPECTED_DECLARATION_FACTS: dict[str, Any] = {
    "name": NAME,
    "roles": ("source",),
    "allowed_settings": ALLOWED_SETTINGS,
    "credential_setting_paths": ("auth",),
    "incremental_extraction": False,
    "rules": (),
    "credential_environment_hints": ("IPF_URL", "IPF_TOKEN"),
    "request_error_modules": (),
}
"""The facts of `infrahub_sync/adapters/declarations/ipfabricsync.adapter.json`, recorded before it was removed."""


def _assert_recorded_facts(declaration: AdapterFileDeclaration) -> None:
    """The declaration states the facts that the packaged declaration stated."""
    facts = declaration_facts(declaration, SETTINGS_BLOCKS)
    assert {fact: facts[fact] for fact in EXPECTED_DECLARATION_FACTS} == EXPECTED_DECLARATION_FACTS
    # The stored field `token` fills the setting `auth`.
    assert facts["credential_fields"].fixed == {"auth": "token"}
    assert facts["credential_fields"].by_setting is None
    # One map for each block of `SETTINGS_BLOCKS`: the fixed fields do not depend on the settings.
    assert [dict(field_map.settings) for field_map in facts["credential_field_maps"]] == [{"auth": "token"}] * 2
    capabilities = facts["capabilities"]
    assert capabilities.roles == frozenset({"source"})
    assert capabilities.allowed_settings == frozenset(ALLOWED_SETTINGS)
    assert capabilities.credential_setting_paths == ("auth",)
    assert capabilities.incremental_extraction is False
    assert capabilities.supported_destination_write_operations == frozenset()
    assert capabilities.destination_schema_validation is False


def _source_declaration() -> AdapterFileDeclaration:
    """The source of the declaration, with the tag and the platform of a file with no compiled code."""
    document = json.loads((PROJECT / DECLARATION_FILE_NAME).read_bytes())
    document.setdefault("python_tag", PURE_PYTHON_TAG)
    document.setdefault("platform", PURE_PLATFORM)
    return parse_declaration(json.dumps(document).encode())


def _toml(path: Path) -> dict[str, Any]:
    tomllib = pytest.importorskip("tomllib", reason="reading a TOML file needs Python 3.11")
    return tomllib.loads(path.read_text(encoding="utf-8"))


# --- Tests that read the repository only ---------------------------------------------------------


def test_the_sync_package_has_no_ip_fabric_module_no_ip_fabric_declaration_and_no_vendor_client() -> None:
    """The module, the packaged declaration and the extra `ipfabric` left the Sync package; the helper stayed.

    The adapter imports `build_mapping` of `infrahub_sync.adapters.utils` by its full name. No extra and
    no dependency of the root `pyproject.toml` names `ipfabric`.
    """
    document = _toml(REPOSITORY_ROOT / "pyproject.toml")
    project = document["project"]
    requirements = [
        *project["dependencies"],
        *(item for items in project["optional-dependencies"].values() for item in items),
    ]
    source = (PROJECT / PACKAGE / "adapter.py").read_text(encoding="utf-8")

    assert not (PACKAGED_ADAPTERS / f"{NAME}.py").exists()
    assert not (PACKAGED_DECLARATIONS / f"{NAME}.adapter.json").exists()
    assert PackagedDeclarationSource().get(NAME) is None
    assert VENDOR_CLIENT not in project["optional-dependencies"]
    assert VENDOR_CLIENT not in {Requirement(item).name for item in requirements}
    assert "\nfrom ." not in source
    assert "from infrahub_sync.adapters.utils import build_mapping" in source
    assert (PACKAGED_ADAPTERS / "utils.py").is_file()


def test_the_source_declaration_states_the_recorded_facts() -> None:
    """Allowed settings, credential settings and fields, incremental extraction, rules, hints, error modules."""
    source = _source_declaration()

    assert source.name == NAME
    _assert_recorded_facts(source)


def test_the_source_declaration_names_the_classes_of_the_project() -> None:
    """`entry` names the package of the project, and the declaration supports this Sync version."""
    source = _source_declaration()

    assert source.entry.adapter == f"{PROJECT_MODULE}:IpfabricsyncAdapter"
    assert source.entry.model == f"{PROJECT_MODULE}:IpfabricsyncModel"
    assert check_sync_versions(source, packaged_provided_libraries().sync_version) == ()


def test_the_project_states_the_version_of_its_declaration_and_the_range_of_the_vendor_client() -> None:
    """One version, one range of Sync versions, and the range of `ipfabric` that the extra `ipfabric` had."""
    project = _toml(PROJECT / "pyproject.toml")["project"]
    source = _source_declaration()
    requirements = {requirement.name: requirement for requirement in map(Requirement, project["dependencies"])}

    assert project["name"] == DISTRIBUTION
    assert project["version"] == source.version
    assert sorted(requirements) == ["infrahub-sync", VENDOR_CLIENT]
    assert str(requirements["infrahub-sync"].specifier) == str(Requirement(f"x{source.sync_versions}").specifier)
    assert str(requirements[VENDOR_CLIENT].specifier) == VENDOR_CLIENT_RANGE


def test_the_lock_records_the_wheel_without_the_module_urllib3_and_the_project_names_no_index() -> None:
    """The lock records the one wheel with its SHA-256; the project states no `installer-arguments` (T174)."""
    pytest.importorskip("tomllib", reason="reading a pyproject.toml needs Python 3.11")
    packages = {package["name"]: package for package in _toml(PROJECT / "uv.lock")["package"]}
    (locked,) = packages["urllib3-future"]["wheels"]

    assert BUILD_TABLE not in (PROJECT / "pyproject.toml").read_text(encoding="utf-8")
    assert "adapter-build" not in _toml(PROJECT / "pyproject.toml").get("tool", {}).get("infrahub-sync", {})
    assert locked["url"].startswith(ISOLATION_INDEX)
    assert locked["url"].endswith("-py3-none-any.whl")
    assert locked["hash"].startswith("sha256:")
    assert "sdist" not in packages["urllib3-future"]


def test_the_lock_of_the_project_has_the_wheel_without_the_module_urllib3() -> None:
    """The development environment of the project gets `urllib3-future` from the second index too."""
    packages = {package["name"]: package for package in _toml(PROJECT / "uv.lock")["package"]}

    assert packages["urllib3-future"]["version"].endswith("+isolation")
    assert packages["urllib3-future"]["source"] == {"registry": ISOLATION_INDEX}
    assert packages["infrahub-sync"]["source"] == {"editable": "../../"}
    assert VENDOR_CLIENT in packages


def test_the_sync_project_does_not_name_the_adapter_project() -> None:
    """The adapter project is no member of a workspace of the Sync project, and is not in its lock."""
    assert DISTRIBUTION not in (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert DISTRIBUTION not in (REPOSITORY_ROOT / "uv.lock").read_text(encoding="utf-8")
    assert "[tool.uv.workspace]" not in (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")


# --- Fake IP Fabric data -------------------------------------------------------------------------

ORDER = ["LocationSite", "DcimPlatform", "DcimDevice"]
IPFABRIC_URL = "https://ipfabric.invalid"
SNAPSHOT_ID = "12dd8c61-129c-431a-b98b-4c9211571f89"
SNAPSHOT_TABLE = "/tables/management/snapshots"
# The rows of the plan that `plan_of_classes` builds, as (action, resource, source identity, new values).
# The device `edge-3` has no row: its site is mandatory and is not found. The site `paris` has no row:
# it is the same on both sides. The site `nice`, which only Infrahub holds, has no row either.
EXPECTED_ACTIONS = [
    ("create", "DcimDevice", "edge-1", {"platform": "ios-xe", "serial": "SN-31", "site": "paris"}),
    ("create", "DcimDevice", "edge-2", {"platform": "junos", "serial": "SN-32", "site": "lyon"}),
    ("create", "DcimPlatform", "junos", {"description": "Platform"}),
    ("create", "LocationSite", "lyon", {}),
    ("update", "DcimPlatform", "ios-xe", {"description": "Platform"}),
]

EXPECTED_FINGERPRINT = "cead85b4596f2fd7248f76abe3c5c8e26c0d4c3382566693a852a065121fdb63"
"""The plan fingerprint (ADR 0007) of the fake data, recorded from the module of the Sync package.

The module `infrahub_sync/adapters/ipfabricsync.py` gave this value before it was removed, and so did
the module of the project, both run by `plan_of_classes` in the environment of `adapters/ipfabricsync/`,
which has `ipfabric`. The adapter file must keep giving it: the comparison "module equals file" ends
with the module.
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
    ("create", "LocationSite", "lyon", "", "", "", "", "", "", ""),
    (
        "update",
        "DcimPlatform",
        "ios-xe",
        "",
        "",
        '{"description": "Old description"}',
        '{"description": "Platform"}',
        "",
        "",
        "",
    ),
    ("create", "DcimPlatform", "junos", "", "", "", '{"description": "Platform"}', "", "", ""),
    (
        "create",
        "DcimDevice",
        "edge-1",
        "",
        "",
        "",
        '{"platform": "ios-xe", "serial": "SN-31", "site": "paris"}',
        "",
        "",
        "",
    ),
    (
        "create",
        "DcimDevice",
        "edge-2",
        "",
        "",
        "",
        '{"platform": "junos", "serial": "SN-32", "site": "lyon"}',
        "",
        "",
        "",
    ),
)
EXPECTED_ROWS = tuple(dict(zip(_ROW_COLUMNS, values, strict=True)) for values in _EXPECTED_ROW_VALUES)
"""The rows of the plan of the fake data, in the order of the plan, recorded from the module of the Sync package."""
_EDGE_3 = {"identity": {"name": "edge-3"}, "kind": "DcimDevice", "source_id": "3303"}
EXPECTED_PROBLEMS = (
    {
        "allowed": None,
        "entry": "problem",
        "field": "site",
        "other_records": [],
        "peer": None,
        "problem_type": "required_relationship_empty_in_source",
        "reason": (
            "DcimDevice record source ID 3303: the source holds no peer for the required relationship site, "
            "so the plan does not change this record."
        ),
        "record": _EDGE_3,
        "value": None,
    },
)
EXPECTED_LEFT_OUT = (
    {
        "cause": "has_problem",
        "depends_on": None,
        "entry": "left_out",
        "loaded": False,
        "problem_types": ["required_relationship_empty_in_source"],
        "record": _EDGE_3,
        "relationship": None,
    },
)
"""The problem and the record left out of the plan, for the device whose site is absent, recorded from the module."""
EXPECTED_TABLE_REQUESTS: list[tuple[str, Any]] = [
    (SNAPSHOT_TABLE, {"status": ["nreg", "unloaded|error"]}),
    ("/tables/inventory/sites", {}),
    ("/tables/inventory/summary/platforms", {"and": [{"platform": ["empty", False]}]}),
    ("/tables/inventory/devices", {}),
]
"""The tables that the client read, in order, with their filters, recorded from the module of the Sync package.

The other requests are those that the constructor of `IPFClient` sends; they depend on the version of
the client, so they are not recorded.
"""
# The requests that are not for a table: what the constructor of `IPFClient` reads. `answer_ipfabric`
# adds the response of `/api/version`.
_FIXED_RESPONSES: dict[str, Any] = {
    "/api/users/me": {"id": "1", "username": "fake-data-only", "roleIds": ["admin"], "token": None},
    "/api/users/me/scopes/api": {"data": []},
    "/api/snapshots": [
        {"id": SNAPSHOT_ID, "licensedDevCount": 3, "errors": [], "version": "8.2.0", "initialVersion": "8.2.0"}
    ],
    "/api/os/hostname": {"hostname": "ipfabric-fake"},
    "/api/reports": [],
    "/api/reports/groups": [],
}


@dataclass(frozen=True)
class FakeRequest:
    """One request that the vendor client sent: its method and path, and for a table its name and filters."""

    method: str
    path: str
    table: str | None = None
    filters: Any = None


def _fake_tables() -> dict[str, list[dict[str, Any]]]:
    """The rows of each IP Fabric table, by the path of the table.

    The device `edge-3` names a site that the table of sites does not return, so the plan has a
    record with a peer that is not found.
    """
    snapshot = {
        "id": SNAPSHOT_ID,
        "name": "fake",
        "status": "done",
        "finishStatus": "done",
        "loading": False,
        "locked": False,
        "totalDevCount": 3,
        "tsStart": 1795000000000,
        "tsEnd": 1795000100000,
        "sites": ["paris", "lyon"],
        "fromArchive": False,
        "loadedSize": 1,
        "unloadedSize": 1,
    }
    return {
        SNAPSHOT_TABLE: [snapshot],
        "/tables/inventory/sites": [{"id": "1101", "siteName": "paris"}, {"id": "1102", "siteName": "lyon"}],
        "/tables/inventory/summary/platforms": [
            {"id": "2201", "platform": "ios-xe"},
            {"id": "2202", "platform": "junos"},
        ],
        "/tables/inventory/devices": [
            {"id": "3301", "hostname": "edge-1", "sn": "SN-31", "siteName": "paris", "platform": "ios-xe"},
            {"id": "3302", "hostname": "edge-2", "sn": "SN-32", "siteName": "lyon", "platform": "junos"},
            {"id": "3303", "hostname": "edge-3", "sn": "SN-33", "siteName": "absent", "platform": "ios-xe"},
        ],
    }


def answer_ipfabric(monkeypatch: pytest.MonkeyPatch, tables: dict[str, list[dict[str, Any]]]) -> list[FakeRequest]:
    """Make each HTTP request of `niquests` return fake IP Fabric data, and return the list of the requests.

    The vendor client runs as it is: only the transport of `niquests` is replaced, as
    `harness.answer_requests` replaces the transport of `requests`. `IPFClient` reads a table in
    two requests: `POST /api/prepared-requests?path=<table>` with the filters, which returns an
    identifier, and `GET /api/prepared-requests/<identifier>/execute`, which returns the rows. A
    request with no fake response fails the test, so the adapter cannot reach a real service.

    `niquests` and `urllib3_future` are imported here and not at the top of the module: the
    environment of the tests does not have them, and they come from the unpacked adapter file.
    """
    adapters = importlib.import_module("niquests.adapters")
    response_class = importlib.import_module("urllib3_future").HTTPResponse
    # The fake server states the version of the client. `IPFClient` holds the description of the API
    # of its own version; for another server version it asks the server for one, and the fake has none.
    release = importlib.metadata.version(VENDOR_CLIENT)
    api_version = "v" + ".".join(release.split(".")[:2])
    fixed = {**_FIXED_RESPONSES, "/api/version": {"apiVersion": api_version, "releaseVersion": release}}
    requested: list[FakeRequest] = []
    prepared: list[str] = []

    def send(self: Any, request: Any, **_options: Any) -> Any:  # noqa: ANN401 - the classes of `niquests`
        url = urlsplit(str(request.url))
        body: Any = None
        if request.method == "GET" and url.path in fixed:
            requested.append(FakeRequest("GET", url.path))
            body = fixed[url.path]
        elif request.method == "POST" and url.path == "/api/prepared-requests":
            table = parse_qs(url.query)["path"][0]
            requested.append(FakeRequest("POST", url.path, table, json.loads(request.body).get("filters")))
            if table in tables:
                prepared.append(table)
                body = {"preparedRequestId": str(len(prepared) - 1)}
        elif request.method == "GET" and url.path.startswith("/api/prepared-requests/"):
            requested.append(FakeRequest("GET", url.path))
            body = {"data": tables[prepared[int(url.path.split("/")[3])]]}
        if body is None:
            pytest.fail(f"the adapter sent {request.method} {request.url}, which has no fake response")
        raw = response_class(
            body=io.BytesIO(json.dumps(body).encode()),
            headers={"Content-Type": "application/json"},
            status=200,
            preload_content=False,
        )
        return self.build_response(request, raw)

    monkeypatch.setattr(adapters.HTTPAdapter, "send", send)
    return requested


def _destination_schema() -> dict[str, Any]:
    """The destination schema record of the three kinds of the plan."""

    def attribute(*, optional: bool = False) -> dict[str, Any]:
        return {"kind": "Text", "optional": optional, "default_value": None, "unique": False, "read_only": False}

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
        "LocationSite": kind({"name": attribute()}),
        "DcimPlatform": kind({"name": attribute(), "description": attribute(optional=True)}),
        "DcimDevice": kind(
            {"name": attribute(), "serial": attribute(optional=True)},
            {
                "site": relationship("LocationSite", optional=False),
                "platform": relationship("DcimPlatform", optional=True),
            },
        ),
    }


def _configuration(env_file: Path) -> SyncInstance:
    """A configuration with a static value, plain attributes, two references and a table with a filter."""

    def field(name: str, mapping: str | None = None, *, reference: str | None = None) -> SchemaMappingField:
        return SchemaMappingField(name=name, mapping=mapping or name, reference=reference)

    def entry(kind: str, table: str, fields: list[SchemaMappingField]) -> SchemaMappingModel:
        return SchemaMappingModel(name=kind, mapping=table, identifiers=["name"], fields=fields)

    return SyncInstance(
        name="ipfabricsync-project-plan",
        directory=".",
        source=SyncAdapter(
            name=NAME,
            settings={
                "base_url": IPFABRIC_URL,
                # A token that is not a secret: no request leaves the process (see `answer_ipfabric`).
                "auth": "fake-data-only",
                # `IPFClient` reads a `.env` file that it looks for from the working directory. This
                # names a file that does not exist, so the client reads no file of the computer.
                "env_file": str(env_file),
            },
        ),
        destination=SyncAdapter(name="infrahub", settings={"url": "https://infrahub.invalid"}),
        order=list(ORDER),
        schema_mapping=[
            entry("LocationSite", "tables/inventory/sites", [field("name", "siteName")]),
            entry(
                "DcimPlatform",
                "tables/inventory/summary/platforms",
                [field("name", "platform"), SchemaMappingField(name="description", static="Platform")],
            ),
            entry(
                "DcimDevice",
                "tables/inventory/devices",
                [
                    field("name", "hostname"),
                    field("serial", "sn"),
                    field("site", "siteName", reference="LocationSite"),
                    field("platform", "platform", reference="DcimPlatform"),
                ],
            ),
        ],
    )


def _destination_nodes() -> dict[str, list[dict[str, Any]]]:
    """The nodes that Infrahub holds: one that is the same, one to update, one that the source lacks."""
    return {
        "LocationSite": [
            {"local_id": "site-paris", "name": "paris"},
            {"local_id": "site-nice", "name": "nice"},
        ],
        "DcimPlatform": [{"local_id": "platform-ios-xe", "name": "ios-xe", "description": "Old description"}],
    }


def plan_of_classes(
    adapter_class: type, model_base: type[DiffSyncModel], directory: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[RecordedPlan, list[FakeRequest]]:
    """Build the plan of one adapter class from the fake IP Fabric data, in the new directory ``directory``.

    The adapter is built by its constructor, so `IPFClient` is the real one and sends each request;
    `answer_ipfabric` answers them. The variables `IPF_*` are removed, because the adapter and the
    client read them when a setting is left out.
    """
    for name in list(os.environ):
        if name.startswith("IPF_"):
            monkeypatch.delenv(name)
    requested = answer_ipfabric(monkeypatch, _fake_tables())
    plan = plan_fingerprint_of(
        adapter_class=adapter_class,
        model_base=model_base,
        configuration=_configuration(directory / "no-such-file.env"),
        destination_schema=_destination_schema(),
        destination_nodes=_destination_nodes(),
        cache_directory=directory / "cache",
        monkeypatch=monkeypatch,
    )
    return plan, requested


def plan_of_unpacked_file(
    unpacked: Path, declaration: AdapterFileDeclaration, directory: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[RecordedPlan, list[FakeRequest], dict[str, Path]]:
    """Import the adapter from an unpacked adapter file, and build its plan from the fake IP Fabric data.

    The third value is the file that each module of the vendor client was loaded from, and the file
    of the module `urllib3`, which must be the one that Sync provides. This function needs a
    computer that can load the compiled libraries of the file.
    """
    with classes_of_unpacked_file(unpacked, declaration.entry.adapter, declaration.entry.model) as (adapter, model):
        plan, requested = plan_of_classes(adapter, model, directory, monkeypatch)
        loaded = (VENDOR_CLIENT, "niquests", "urllib3_future", "urllib3", *COMPILED_MODULES)
        origins = {name: Path(str(importlib.import_module(name).__file__)).resolve() for name in loaded}
    return plan, requested, origins


def assert_the_plan_of_the_fake_data(plan: RecordedPlan, requested: list[FakeRequest]) -> None:
    """Assert the exact actions of the plan, and the tables and filters that the adapter asked for."""
    actions = sorted(
        (row["action"], row["resource"], row["source_id"], json.loads(row["new_value"] or "{}")) for row in plan.rows
    )
    assert actions == EXPECTED_ACTIONS
    tables = {
        request.table: request.filters
        for request in requested
        if request.table is not None and request.table != SNAPSHOT_TABLE
    }
    assert tables == {
        "/tables/inventory/sites": {},
        # The filter that the adapter adds for this table: no row with an empty platform.
        "/tables/inventory/summary/platforms": {"and": [{"platform": ["empty", False]}]},
        "/tables/inventory/devices": {},
    }
    assert plan.source_class.__module__ == PROJECT_MODULE

    # The values that the module of the Sync package gave, recorded.
    assert plan.fingerprint == EXPECTED_FINGERPRINT
    assert plan.rows == EXPECTED_ROWS
    assert plan.problems == EXPECTED_PROBLEMS
    assert plan.left_out == EXPECTED_LEFT_OUT
    assert plan.kept == ()
    assert [(request.table, request.filters) for request in requested if request.table is not None] == (
        EXPECTED_TABLE_REQUESTS
    )


# --- Tests that build the adapter file -----------------------------------------------------------


def _host_runs(built: BuiltAdapterFile) -> bool:
    """Whether this computer can load the compiled libraries of the file."""
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(host_platform.machine().lower(), host_platform.machine())
    tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
    return sys.platform == "linux" and built.platform == f"linux_{machine}" and built.python_tag == tag


@pytest.fixture(scope="module")
def built(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> BuiltAdapterFile:
    """The adapter file of the project, built once for each platform of the Sync image."""
    platform: str = request.param
    return build_project(NAME, tmp_path_factory.mktemp(f"{NAME}-{platform}"), platform=platform)


@pytest.fixture(scope="module")
def unpacked(built: BuiltAdapterFile, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The directory that the adapter file is unpacked into, as the worker unpacks it."""
    directory = tmp_path_factory.mktemp(f"{NAME}-unpacked") / "file"
    unpack(built.path, directory, DEFAULT_ARCHIVE_LIMITS)
    return directory


@pytest.mark.network
@pytest.mark.parametrize("built", PLATFORMS, indirect=True)
def test_the_file_passes_the_checks_and_states_the_tag_and_the_platform(
    built: BuiltAdapterFile, request: pytest.FixtureRequest
) -> None:
    """The checks of registration find nothing, and the file is for `cp313` on the platform of the build."""
    platform = request.node.callspec.params["built"]
    provided = packaged_provided_libraries()
    target = target_of(provided, platform.removeprefix("linux_"))
    view = read_archive(built.path, DEFAULT_ARCHIVE_LIMITS)
    declaration = parse_declaration(view.declaration)

    assert (built.name, built.version) == (NAME, "1.0.0")
    assert (built.python_tag, built.platform) == ("cp313", platform)
    assert (declaration.python_tag, declaration.platform) == ("cp313", platform)
    assert provided.python_tag == "cp313"
    assert built.path.name == f"ipfabricsync-1.0.0-cp313-{platform}.adapter.zip"
    assert check_sync_versions(declaration, provided.sync_version) == ()
    assert check_libraries(view, declaration, provided, target) == ()


@pytest.mark.network
@pytest.mark.parametrize("built", PLATFORMS, indirect=True)
def test_the_file_carries_the_vendor_client_and_nothing_that_sync_provides(
    built: BuiltAdapterFile, request: pytest.FixtureRequest
) -> None:
    """The file holds `ipfabric` and its libraries, no module `urllib3`, and no `.pth` file."""
    machine = request.node.callspec.params["built"].removeprefix("linux_")
    provided = packaged_provided_libraries()
    view = read_archive(built.path, DEFAULT_ARCHIVE_LIMITS)
    carried = {str(canonicalize_name(str(distribution.name))): distribution for distribution in view.distributions}
    top_level = {member.split("/", 1)[0] for member in view.members}
    tags = {name: distribution.wheel_tags or () for name, distribution in carried.items()}
    compiled = {name for name, stated in tags.items() if any(not tag.endswith("-any") for tag in stated)}

    assert CLIENT_LIBRARIES | {DISTRIBUTION} <= set(carried)
    assert not set(carried) & set(provided.versions)
    assert str(carried["urllib3-future"].version).endswith("+isolation")
    assert {PACKAGE, VENDOR_CLIENT, "niquests", "urllib3_future"} <= top_level
    assert "urllib3" not in top_level
    assert not top_level & provided.regular_modules
    assert not [member for member in view.members if member.endswith(".pth")]
    assert not [member for member in view.members if member.startswith("bin/")]
    assert compiled == COMPILED_LIBRARIES
    for name in compiled:
        assert all(tag.endswith(f"_{machine}") for tag in tags[name]), name


@pytest.mark.network
@pytest.mark.parametrize("built", PLATFORMS, indirect=True)
def test_the_file_states_the_requirements_of_the_project_and_no_path(built: BuiltAdapterFile) -> None:
    """The path of the Sync checkout that development uses is in no member of the file."""
    with zipfile.ZipFile(built.path) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    own = {name: content for name, content in members.items() if name.startswith(f"{PACKAGE}-1.0.0.dist-info/")}
    metadata = own[f"{PACKAGE}-1.0.0.dist-info/METADATA"].decode()
    requires = sorted(line.removeprefix("Requires-Dist: ") for line in metadata.splitlines() if "Requires-Dist" in line)

    # The build process writes each requirement of `pyproject.toml` as the project states it.
    assert requires == ["infrahub-sync>=3.0.0a1,<4", "ipfabric>=8.0,<9"]
    for name, content in own.items():
        assert b"file://" not in content, name
        assert ISOLATION_INDEX.encode() not in content, name
    for name, content in members.items():
        assert str(REPOSITORY_ROOT).encode() not in content, name
    assert not any(name.endswith(("direct_url.json", ".pyc")) for name in members)


@pytest.mark.network
@pytest.mark.parametrize("built", PLATFORMS, indirect=True)
def test_the_declaration_of_the_file_states_the_recorded_facts(built: BuiltAdapterFile) -> None:
    """The declaration that registration reads from the file states the facts of the packaged declaration."""
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)
    source = _source_declaration()

    _assert_recorded_facts(declaration)
    assert declaration == source.model_copy(update={"python_tag": built.python_tag, "platform": built.platform})


@pytest.mark.network
def test_the_build_is_refused_without_the_additional_index_of_its_caller(tmp_path: Path) -> None:
    """The lock records the wheel `+isolation`; the public package index does not hold it, and no other wheel is taken.

    Without the additional index that CI and the image stage pass (FR-082), the download step finds no
    index of the caller that holds the locked wheel, and the build writes no file.
    """
    with pytest.raises(AdapterBuildError) as error:
        build_adapter_file(PROJECT, tmp_path / "output", platform=PLATFORMS[0])

    assert error.value.code == "adapter-library-no-wheel"
    assert "urllib3-future" in str(error.value)
    assert not (tmp_path / "output").exists()


@pytest.mark.network
@pytest.mark.parametrize("built", PLATFORMS, indirect=True)
def test_the_adapter_loads_from_the_file_and_builds_a_plan_from_fake_data(
    built: BuiltAdapterFile, unpacked: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SC-002 for IP Fabric: the adapter and its vendor client come from the file, and the plan is the expected one.

    This test runs only where the compiled libraries of the file load: Linux, with the processor
    type and the Python version of the file. Elsewhere `plan_of_unpacked_file` is run by hand in a
    container of that platform.
    """
    if not _host_runs(built):
        pytest.skip(f"this computer cannot load compiled code for {built.python_tag} on {built.platform}")
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)
    entries = [declaration.entry.adapter, declaration.entry.model]

    in_new_process = origins_in_new_process(unpacked, entries)
    plan, requested, origins = plan_of_unpacked_file(unpacked, declaration, tmp_path, monkeypatch)

    expected = (unpacked / PACKAGE / "adapter.py").resolve()
    assert in_new_process == dict.fromkeys(entries, (expected, True))
    for name, origin in origins.items():
        assert (unpacked.resolve() in origin.parents) is (name != "urllib3"), name
    assert PROJECT_MODULE not in sys.modules
    assert_the_plan_of_the_fake_data(plan, requested)
