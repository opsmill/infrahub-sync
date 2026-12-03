"""The Prometheus adapter file gives the plan that the Prometheus module of the Sync package gave (spec 031, SC-002).

The module `infrahub_sync/adapters/prometheus.py` and its packaged declaration left the Sync package
with task T067. Before they left, these tests compared the module and the adapter file of the
project `adapters/prometheus/`. The values that the module gave are now literal: the plan rows, the
plan fingerprint and the facts of the declaration.

The first tests read files of the repository only and run in the unit tier. The tests marked
`network` build the adapter file of the project, for which the installer reads the package index for
`prometheus-client`. Run them with:

    uv run pytest -m network tests/adapters_parity/test_prometheus_project.py

They build two files. The Sync package no longer requires `prometheus-client`, but Prefect does, so
a Sync release with the `service` extra still provides it. The file named `provided` is the file of
today: the build leaves `prometheus-client` out. The file named `carried` is built for a Sync release
that does not provide `prometheus-client`, as a release would be whose Prefect stops requiring it:
the file carries it.

Two names: the distribution is `prometheus-client`, and its module is `prometheus_client`.
"""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from packaging.requirements import Requirement
from requests.adapters import HTTPAdapter

from infrahub_sync import (
    SchemaMappingField,
    SchemaMappingModel,
    SchemaMappingTransform,
    SyncAdapter,
    SyncInstance,
)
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
    provided_without,
)

if TYPE_CHECKING:
    from infrahub_sync.adapter_files.build import BuiltAdapterFile
    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration
    from infrahub_sync.adapter_files.libraries import ProvidedLibraries

NAME = "prometheus"
VENDOR_CLIENT = "prometheus-client"
VENDOR_CLIENT_RANGE = "<1,>=0.20"
VENDOR_MODULE = "prometheus_client"
PROJECT = ADAPTER_PROJECTS / NAME
PROJECT_MODULE = "infrahub_sync_prometheus.adapter"
BUILDS = ("provided", "carried")
# One block of settings for each value of `auth_method`: the credential fields depend on it.
SETTINGS_BLOCKS: tuple[dict[str, Any], ...] = (
    {},
    {"url": "https://prometheus.invalid", "auth_method": "none"},
    {"url": "https://prometheus.invalid", "auth_method": "basic"},
    {"url": "https://prometheus.invalid", "auth_method": "bearer", "mode": "api"},
)
# The variables that the adapter reads before the settings. A value of the environment of the test
# would replace the address or add a credential.
ADAPTER_VARIABLES = ("PROM_URL", "PROM_ADDRESS", "PROM_USERNAME", "PROM_PASSWORD", "PROM_TOKEN")

ALLOWED_SETTINGS = (
    "auth_method",
    "endpoint",
    "mode",
    "password",
    "promql",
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
    "rules": (),
    "credential_environment_hints": ("PROM_URL", "PROM_TOKEN"),
    "request_error_modules": (),
}
"""The facts of `infrahub_sync/adapters/declarations/prometheus.adapter.json`, recorded before it was removed."""


def _source_declaration() -> AdapterFileDeclaration:
    """The source of the declaration, with the tag and the platform that the build gives a file with no compiled code."""
    document = json.loads((PROJECT / DECLARATION_FILE_NAME).read_bytes())
    document.setdefault("python_tag", PURE_PYTHON_TAG)
    document.setdefault("platform", PURE_PLATFORM)
    return parse_declaration(json.dumps(document).encode())


def _assert_recorded_facts(declaration: AdapterFileDeclaration) -> None:
    """The declaration states the facts that the packaged declaration stated."""
    facts = declaration_facts(declaration, SETTINGS_BLOCKS)
    assert {fact: facts[fact] for fact in EXPECTED_DECLARATION_FACTS} == EXPECTED_DECLARATION_FACTS
    assert facts["credential_fields"].fixed == {}
    by_setting = facts["credential_fields"].by_setting
    assert by_setting is not None
    assert (by_setting.setting, by_setting.default) == ("auth_method", "none")
    assert by_setting.values == {
        "none": {},
        "basic": {"username": "username", "password": "password"},
        "bearer": {"token": "token"},
    }
    # One map for each block of `SETTINGS_BLOCKS`: no method, `none`, `basic`, `bearer`.
    assert [dict(field_map.settings) for field_map in facts["credential_field_maps"]] == [
        {},
        {},
        {"username": "username", "password": "password"},
        {"token": "token"},
    ]
    capabilities = facts["capabilities"]
    assert capabilities.roles == frozenset({"source"})
    assert capabilities.allowed_settings == frozenset(ALLOWED_SETTINGS)
    assert capabilities.credential_setting_paths == ("token", "username", "password")
    assert capabilities.incremental_extraction is False
    assert capabilities.supported_destination_write_operations == frozenset()
    assert capabilities.destination_schema_validation is False


# --- Tests that read the repository only ---------------------------------------------------------


def test_the_sync_package_has_no_prometheus_module_no_prometheus_declaration_and_no_requirement_of_the_client() -> None:
    """The module, the packaged declaration and the requirement of `prometheus-client` left the Sync package.

    Prefect still requires `prometheus-client`, so Sync still provides it: the client is in the
    provided libraries, and the file built for this Sync release does not carry it.
    """
    tomllib = pytest.importorskip("tomllib", reason="reading a pyproject.toml needs Python 3.11")
    project = tomllib.loads((REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    requirements = [
        *project["dependencies"],
        *(item for items in project["optional-dependencies"].values() for item in items),
    ]

    assert not (PACKAGED_ADAPTERS / f"{NAME}.py").exists()
    assert not (PACKAGED_DECLARATIONS / f"{NAME}.adapter.json").exists()
    assert PackagedDeclarationSource().get(NAME) is None
    assert VENDOR_CLIENT not in {Requirement(item).name for item in requirements}
    assert VENDOR_CLIENT in {library.name for library in packaged_provided_libraries().libraries}


def test_the_source_declaration_states_the_recorded_facts() -> None:
    """Allowed settings, credential settings and fields, incremental extraction, rules, hints, error modules."""
    _assert_recorded_facts(_source_declaration())


def test_the_source_declaration_names_the_classes_of_the_project() -> None:
    """`entry` names the package of the project, and the declaration supports this Sync version."""
    source = _source_declaration()

    assert source.entry.adapter == f"{PROJECT_MODULE}:PrometheusAdapter"
    assert source.entry.model == f"{PROJECT_MODULE}:PrometheusModel"
    assert check_sync_versions(source, packaged_provided_libraries().sync_version) == ()


def test_the_project_states_the_version_of_its_declaration_and_the_range_of_the_vendor_client() -> None:
    """One version, one range of Sync versions, and the range of `prometheus-client` that the Sync package had."""
    tomllib = pytest.importorskip("tomllib", reason="reading a pyproject.toml needs Python 3.11")
    project = tomllib.loads((PROJECT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    source = _source_declaration()
    requirements = {requirement.name: requirement for requirement in map(Requirement, project["dependencies"])}

    assert project["name"] == "infrahub-sync-prometheus"
    assert project["version"] == source.version
    assert sorted(requirements) == ["infrahub-sync", VENDOR_CLIENT]
    assert str(requirements["infrahub-sync"].specifier) == str(Requirement(f"x{source.sync_versions}").specifier)
    assert str(requirements[VENDOR_CLIENT].specifier) == VENDOR_CLIENT_RANGE


def test_the_sync_project_does_not_name_the_adapter_project() -> None:
    """The adapter project is no member of a workspace of the Sync project, and is not in its lock."""
    assert "infrahub-sync-prometheus" not in (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "infrahub-sync-prometheus" not in (REPOSITORY_ROOT / "uv.lock").read_text(encoding="utf-8")
    assert "[tool.uv.workspace]" not in (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")


# --- Tests that build the adapter file -----------------------------------------------------------


@pytest.fixture(scope="module")
def provided_libraries() -> dict[str, ProvidedLibraries]:
    """The provided libraries of each build: those of this Sync release, and those without `prometheus-client`."""
    return {"provided": packaged_provided_libraries(), "carried": provided_without(VENDOR_CLIENT)}


@pytest.fixture(scope="module")
def built(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
    provided_libraries: dict[str, ProvidedLibraries],
) -> BuiltAdapterFile:
    """The adapter file of the project, built once for each kind of build."""
    kind: str = request.param
    return build_project(NAME, tmp_path_factory.mktemp(f"prometheus-{kind}"), provided=provided_libraries[kind])


@pytest.fixture(scope="module")
def unpacked(built: BuiltAdapterFile, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The directory that the adapter file is unpacked into, as the worker unpacks it."""
    directory = tmp_path_factory.mktemp("prometheus-unpacked") / "file"
    unpack(built.path, directory, DEFAULT_ARCHIVE_LIMITS)
    return directory


@pytest.mark.network
@pytest.mark.parametrize("built", BUILDS, indirect=True)
def test_the_file_passes_the_checks_and_has_no_compiled_code(
    built: BuiltAdapterFile, provided_libraries: dict[str, ProvidedLibraries], request: pytest.FixtureRequest
) -> None:
    """The checks of registration find nothing, and the file is `py3` and `any`."""
    provided = provided_libraries[request.node.callspec.params["built"]]
    view = read_archive(built.path, DEFAULT_ARCHIVE_LIMITS)
    declaration = parse_declaration(view.declaration)

    assert (built.name, built.version) == (NAME, "1.0.0")
    assert (built.python_tag, built.platform) == (PURE_PYTHON_TAG, PURE_PLATFORM)
    assert (declaration.python_tag, declaration.platform) == (PURE_PYTHON_TAG, PURE_PLATFORM)
    assert built.path.name == "prometheus-1.0.0-py3-any.adapter.zip"
    assert check_sync_versions(declaration, provided.sync_version) == ()
    for machine in ("x86_64", "aarch64"):
        assert check_libraries(view, declaration, provided, target_of(provided, machine)) == ()


@pytest.mark.network
@pytest.mark.parametrize("built", BUILDS, indirect=True)
def test_the_file_carries_the_vendor_client_only_when_sync_does_not_provide_it(
    built: BuiltAdapterFile, request: pytest.FixtureRequest
) -> None:
    """Today's file holds the adapter alone; the file for a Sync without the client holds `prometheus_client` too."""
    kind = request.node.callspec.params["built"]
    view = read_archive(built.path, DEFAULT_ARCHIVE_LIMITS)
    carried = sorted(distribution.name for distribution in view.distributions)
    top_level = sorted({member.split("/", 1)[0] for member in view.members if "/" in member})

    if kind == "provided":
        assert carried == ["infrahub-sync-prometheus"]
        assert top_level == ["infrahub_sync_prometheus", "infrahub_sync_prometheus-1.0.0.dist-info"]
    else:
        # The name is the `Name` line of the `METADATA` of each distribution, and `prometheus-client`
        # 0.26.0 states `prometheus_client` there.
        assert carried == ["infrahub-sync-prometheus", VENDOR_MODULE]
        # `prometheus-client` requires no other library.
        assert {name for name in top_level if not name.endswith(".dist-info")} == {
            "infrahub_sync_prometheus",
            VENDOR_MODULE,
        }
        assert f"{VENDOR_MODULE}/parser.py" in view.members


@pytest.mark.network
@pytest.mark.parametrize("built", BUILDS, indirect=True)
def test_the_file_states_the_requirements_of_the_project_and_no_path(built: BuiltAdapterFile) -> None:
    """The path of the Sync checkout that development uses is in no member of the file."""
    with zipfile.ZipFile(built.path) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    metadata = members["infrahub_sync_prometheus-1.0.0.dist-info/METADATA"].decode()
    requires = sorted(line.removeprefix("Requires-Dist: ") for line in metadata.splitlines() if "Requires-Dist" in line)

    # The build process writes each requirement of `pyproject.toml` as the project states it.
    assert requires == ["infrahub-sync>=3.0.0a1,<4", "prometheus-client>=0.20,<1"]
    for name, content in members.items():
        assert b"file://" not in content, name
        assert str(REPOSITORY_ROOT).encode() not in content, name
    assert not any(name.endswith(("direct_url.json", ".pyc")) for name in members)


@pytest.mark.network
@pytest.mark.parametrize("built", BUILDS, indirect=True)
def test_the_declaration_of_the_file_states_the_recorded_facts(built: BuiltAdapterFile) -> None:
    """The declaration that registration reads from the file states the facts of the packaged declaration."""
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)

    _assert_recorded_facts(declaration)
    assert declaration == _source_declaration()


@pytest.mark.network
@pytest.mark.parametrize("built", BUILDS, indirect=True)
def test_a_new_process_loads_the_adapter_classes_from_the_file(
    built: BuiltAdapterFile, unpacked: Path, request: pytest.FixtureRequest
) -> None:
    """With the unpacked file appended to the import path, both classes come from the file."""
    if request.node.callspec.params["built"] == "provided":
        pytest.importorskip(VENDOR_MODULE)
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)
    entries = [declaration.entry.adapter, declaration.entry.model]

    origins = origins_in_new_process(unpacked, entries)

    expected = (unpacked / "infrahub_sync_prometheus" / "adapter.py").resolve()
    assert origins == dict.fromkeys(entries, (expected, True))
    assert REPOSITORY_ROOT not in expected.parents


# --- The plan from recorded data (SC-002) --------------------------------------------------------

ORDER = ["VirtualizationVirtualMachine", "VirtualizationVMNetworkInterface"]
PROMETHEUS_URL = "https://prometheus.invalid"
MODES = ("scrape", "api")
INSTANCE = "node-1:9100"

EXPECTED_FINGERPRINT = "c3a59849fe947b0ca45c594daf542376ad526e52698da903166f370dfb828019"
"""The plan fingerprint (ADR 0007) of the recorded data, recorded from the module of the Sync package.

The module `infrahub_sync/adapters/prometheus.py` gave this value in both modes before it was removed.
The adapter file must keep giving it: the comparison "module equals file" ends with the module.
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
        "VirtualizationVirtualMachine",
        "node-1",
        "",
        "",
        '{"os_name": "Old system"}',
        '{"os_name": "Linux"}',
        "",
        "",
        "",
    ),
    (
        "create",
        "VirtualizationVMNetworkInterface",
        "eth1",
        "",
        "",
        "",
        '{"mtu": 9000, "role": "monitored", "vm_name": "unknown"}',
        "",
        "",
        "",
    ),
    (
        "create",
        "VirtualizationVMNetworkInterface",
        "lo",
        "",
        "",
        "",
        '{"mtu": 65536, "role": "monitored", "vm_name": "unknown"}',
        "",
        "",
        "",
    ),
)
EXPECTED_ROWS = tuple(dict(zip(_ROW_COLUMNS, values, strict=True)) for values in _EXPECTED_ROW_VALUES)
"""The rows of the plan of the recorded data, recorded from the module of the Sync package, in both modes.

The virtual machine is updated, so the transform gave the memory that Infrahub holds. `eth0` has no
row, so its `lookup(...)` found the node. `eth1` and `lo` are created with the default of the
`lookup(...)`. `eth9`, which the source lacks, has no row.
"""
EXPECTED_REQUESTS = {
    "scrape": [("/metrics", None)],
    "api": [
        ("/api/v1/query", "node_memory_MemTotal_bytes"),
        ("/api/v1/query", "node_network_mtu_bytes"),
        ("/api/v1/query", "node_uname_info"),
    ],
}
"""The requests of each mode, sorted: the path of the URL and the PromQL query."""

# What an exporter returns in the text exposition format. `prometheus_client.parser` reads it. Every
# family is a gauge, so the name of a sample is the name of its family. No value is NaN: two plans
# with a NaN would not compare as equal.
EXPOSITION_TEXT = f"""\
# HELP node_uname_info Labeled system information as provided by the uname system call.
# TYPE node_uname_info gauge
node_uname_info{{instance="{INSTANCE}",machine="x86_64",nodename="node-1",release="6.8.0",sysname="Linux"}} 1
# HELP node_memory_MemTotal_bytes Memory information field MemTotal_bytes.
# TYPE node_memory_MemTotal_bytes gauge
node_memory_MemTotal_bytes 8.589934592e+09
# HELP node_network_mtu_bytes Network device property: mtu_bytes
# TYPE node_network_mtu_bytes gauge
node_network_mtu_bytes{{device="eth0",instance="{INSTANCE}"}} 1500
node_network_mtu_bytes{{device="eth1",instance="node-2:9100"}} 9000
node_network_mtu_bytes{{device="lo"}} 65536
"""


def _vector(name: str, samples: list[tuple[dict[str, str], str]]) -> dict[str, Any]:
    """One response of the Prometheus HTTP API to an instant query: a vector with one entry for each sample."""
    result = [{"metric": {"__name__": name, **labels}, "value": [1764072000.0, value]} for labels, value in samples]
    return {"status": "success", "data": {"resultType": "vector", "result": result}}


def _recorded_responses() -> dict[tuple[str, str | None], tuple[str, str]]:
    """The content type and the body of each response, by the path of the URL and the PromQL query.

    The same three metrics in both forms: the text that an exporter returns for `/metrics` (scrape
    mode), and the JSON that the Prometheus HTTP API returns for each query (API mode).

    The interface `eth1` names an instance that no `node_uname_info` sample has, and the interface
    `lo` has no instance label, so the plan has both outcomes of a `lookup(...)` that finds no match.
    """
    uname = {"instance": INSTANCE, "machine": "x86_64", "nodename": "node-1", "release": "6.8.0", "sysname": "Linux"}
    queries = {
        "node_uname_info": _vector("node_uname_info", [(uname, "1")]),
        "node_memory_MemTotal_bytes": _vector("node_memory_MemTotal_bytes", [({}, "8589934592")]),
        "node_network_mtu_bytes": _vector(
            "node_network_mtu_bytes",
            [
                ({"device": "eth0", "instance": INSTANCE}, "1500"),
                ({"device": "eth1", "instance": "node-2:9100"}, "9000"),
                ({"device": "lo"}, "65536"),
            ],
        ),
    }
    responses: dict[tuple[str, str | None], tuple[str, str]] = {
        ("/metrics", None): ("text/plain; version=0.0.4; charset=utf-8", EXPOSITION_TEXT)
    }
    for query, body in queries.items():
        responses["/api/v1/query", query] = ("application/json", json.dumps(body))
    return responses


def _answer_requests(
    monkeypatch: pytest.MonkeyPatch, responses: dict[tuple[str, str | None], tuple[str, str]]
) -> list[tuple[str, str | None]]:
    """Make each HTTP request of `requests` return the recorded response of its URL path and PromQL query.

    `answer_requests` of the harness returns JSON only and ignores the query of the URL. This adapter
    reads the text exposition format in scrape mode, and in API mode every resource has the same path
    and differs by the parameter `query`. So this module has its own stand-in for the transport of
    `requests`. A request with no recorded response fails the test, and so does any method other
    than GET, so the adapter cannot reach a real service. The value returned is the list that each
    request is added to.
    """
    requested: list[tuple[str, str | None]] = []

    def send(_self: HTTPAdapter, request: requests.PreparedRequest, **_options: Any) -> requests.Response:  # noqa: ANN401
        parts = urlsplit(str(request.url))
        key = (parts.path, next(iter(parse_qs(parts.query).get("query", [])), None))
        requested.append(key)
        if request.method != "GET" or key not in responses:
            pytest.fail(f"the adapter sent {request.method} {request.url}, which has no recorded response")
        content_type, body = responses[key]
        response = requests.Response()
        response.status_code = 200
        response.headers["Content-Type"] = content_type
        response.encoding = "utf-8"
        response._content = body.encode()
        response.url = str(request.url)
        response.request = request
        return response

    monkeypatch.setattr(HTTPAdapter, "send", send)
    return requested


def _destination_schema() -> dict[str, Any]:
    """The destination schema record of the two kinds of the recorded plan."""

    def attribute(kind: str = "Text", *, optional: bool = False) -> dict[str, Any]:
        return {"kind": kind, "optional": optional, "default_value": None, "unique": False, "read_only": False}

    def kind(attributes: dict[str, Any]) -> dict[str, Any]:
        return {
            "human_friendly_id": [f"{next(iter(attributes))}__value"],
            "uniqueness_constraints": [],
            "attributes": attributes,
            "relationships": {},
        }

    return {
        "VirtualizationVirtualMachine": kind(
            {
                "name": attribute(),
                "os_name": attribute(optional=True),
                "architecture": attribute(optional=True),
                "mem_total_bytes": attribute("Number", optional=True),
                "status": attribute(optional=True),
            }
        ),
        "VirtualizationVMNetworkInterface": kind(
            {
                "name": attribute(),
                "mtu": attribute("Number", optional=True),
                "vm_name": attribute(optional=True),
                "role": attribute(optional=True),
            }
        ),
    }


def _configuration(mode: str) -> SyncInstance:
    """The mapping of the node_exporter example, shortened: labels, a value, a static value and both kinds of lookup."""

    def field(name: str, mapping: str | None = None, *, static: str | None = None) -> SchemaMappingField:
        return SchemaMappingField(name=name, mapping=None if static is not None else mapping or name, static=static)

    settings: dict[str, Any] = {"url": PROMETHEUS_URL, "mode": mode}
    if mode == "api":
        settings["promql"] = {
            "resources": {
                "node_uname_info": "node_uname_info",
                "node_memory_MemTotal_bytes": "node_memory_MemTotal_bytes",
                "node_network_mtu_bytes": "node_network_mtu_bytes",
            }
        }
    return SyncInstance(
        name=f"prometheus-project-parity-{mode}",
        directory=".",
        source=SyncAdapter(name=NAME, settings=settings),
        destination=SyncAdapter(name="infrahub", settings={"url": "https://infrahub.invalid"}),
        order=list(ORDER),
        schema_mapping=[
            SchemaMappingModel(
                name="VirtualizationVirtualMachine",
                mapping="node_uname_info",
                identifiers=["name"],
                fields=[
                    field("name", "labels.nodename"),
                    field("os_name", "labels.sysname"),
                    field("architecture", "labels.machine"),
                    field("mem_total_bytes", "mem_total_t"),
                    field("status", static="active"),
                ],
                transforms=[
                    # The `lookup` callable that the adapter adds to each sample, as the example uses it.
                    SchemaMappingTransform(
                        field="mem_total_t",
                        expression="{{ (lookup('node_memory_MemTotal_bytes', {}, 'value') or 0) | int }}",
                    )
                ],
            ),
            SchemaMappingModel(
                name="VirtualizationVMNetworkInterface",
                mapping="node_network_mtu_bytes",
                identifiers=["name"],
                fields=[
                    field("name", "labels.device"),
                    field("mtu", "value"),
                    # The `lookup(...)` mapping: the name of the node with the same `instance` label.
                    field("vm_name", "lookup(node_uname_info, labels.instance, labels.nodename, unknown)"),
                    field("role", static="monitored"),
                ],
            ),
        ],
    )


def _destination_nodes() -> dict[str, list[dict[str, Any]]]:
    """The nodes that Infrahub holds: one to update, one that is the same, one that the source lacks."""
    return {
        "VirtualizationVirtualMachine": [
            {
                "local_id": "vm-node-1",
                "name": "node-1",
                "os_name": "Old system",
                "architecture": "x86_64",
                "mem_total_bytes": 8589934592,
                "status": "active",
            }
        ],
        "VirtualizationVMNetworkInterface": [
            {"local_id": "if-eth0", "name": "eth0", "mtu": 1500, "vm_name": "node-1", "role": "monitored"},
            {"local_id": "if-eth9", "name": "eth9", "mtu": 1500, "vm_name": "node-1", "role": "monitored"},
        ],
    }


@pytest.mark.network
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("built", BUILDS, indirect=True)
def test_the_plan_from_recorded_data_is_the_recorded_plan_of_the_package_module(
    built: BuiltAdapterFile,
    unpacked: Path,
    mode: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SC-002 for Prometheus: the adapter file gives the plan rows and fingerprint that the module of the package gave.

    The plan comes from recorded responses and recorded nodes of the destination. The adapter class
    is built by its constructor and sends its requests through `requests`; only the transport is
    replaced. In scrape mode `prometheus_client.parser` reads the recorded text; in API mode the
    adapter reads the recorded JSON of each PromQL query.
    """
    if not (unpacked / VENDOR_MODULE).is_dir():
        # The `provided` build: Sync provides `prometheus_client`, so the file does not carry it.
        pytest.importorskip(VENDOR_MODULE)
    for variable in ADAPTER_VARIABLES:
        monkeypatch.delenv(variable, raising=False)
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)
    requested = _answer_requests(monkeypatch, _recorded_responses())

    with classes_of_unpacked_file(unpacked, declaration.entry.adapter, declaration.entry.model) as (adapter, model):
        adapter_file = sys.modules[adapter.__module__].__file__
        assert adapter_file is not None
        assert unpacked.resolve() in Path(adapter_file).resolve().parents
        from_file = plan_fingerprint_of(
            adapter_class=adapter,
            model_base=model,
            configuration=_configuration(mode),
            destination_schema=_destination_schema(),
            destination_nodes=_destination_nodes(),
            cache_directory=tmp_path / "file",
            monkeypatch=monkeypatch,
        )
    assert PROJECT_MODULE not in sys.modules

    assert from_file.source_class.__module__ == PROJECT_MODULE
    assert from_file.fingerprint == EXPECTED_FINGERPRINT
    assert from_file.rows == EXPECTED_ROWS
    assert sorted(requested) == EXPECTED_REQUESTS[mode]
