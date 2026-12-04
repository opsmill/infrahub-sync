"""The Microsoft Graph adapter project: its code, its first declaration and its adapter file (spec 031).

The module `infrahub_sync/adapters/msgraphsync.py` left the Sync package with task T071. Before it
left, these tests compared it with the project `adapters/msgraphsync/`, whose copy added how a
registered run selects its credentials. The values that the module gave are now literal: the plan
fingerprint, the plan rows, the requests and the settings that it read. Two points differ from the
other adapter projects:

- The Sync package never had a declaration of this adapter, so no test compares two declarations. The
  tests compare the declaration of the project with the adapter code.
- The root environment does not have `msgraph-sdk` or `azure-identity`. The tests with no marker
  therefore read the adapter code as text and never import it. The tests marked `network` import the
  adapter from the built file, which carries both clients.

The tests marked `network` build the adapter file once for each platform of the Sync image; the
installer reads the package index. Run them with:

    uv run pytest -m network tests/adapters_parity/test_msgraphsync_project.py
"""

from __future__ import annotations

import ast
import importlib.util
import json
import subprocess  # noqa: S404 - an argument list for `sys.executable`, with no shell
import sys
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import pytest
import yaml
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from infrahub_sync import SchemaMappingField, SchemaMappingFilter, SchemaMappingModel, SyncAdapter, SyncInstance
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, read_archive, unpack
from infrahub_sync.adapter_files.build import PLATFORMS
from infrahub_sync.adapter_files.declaration import (
    DECLARATION_FILE_NAME,
    declared_capabilities,
    declared_credential_field_map,
    parse_declaration,
)
from infrahub_sync.adapter_files.libraries import (
    check_libraries,
    check_sync_versions,
    packaged_provided_libraries,
    target_of,
)
from infrahub_sync.configuration import collect_findings, parse_configuration_package, validate_package_credentials
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS, PackagedDeclarationSource
from infrahub_sync.configuration.credentials import is_registered_context
from infrahub_sync.configuration.models import CREDENTIAL_SETTING_NAMES
from infrahub_sync.configuration.runtime import resolve_runtime_instance
from infrahub_sync.execution import collect_secret_values
from tests.adapters_parity.harness import (
    ADAPTER_PROJECTS,
    PACKAGED_ADAPTERS,
    REPOSITORY_ROOT,
    RecordedPlan,
    build_project,
    classes_of_unpacked_file,
    plan_fingerprint_of,
)
from tests.adapters_parity.harness import (
    PACKAGED_DECLARATIONS as PACKAGED_DECLARATION_FILES,
)
from tests.declaration_sources import InMemoryDeclarationSource

if TYPE_CHECKING:
    from collections.abc import Callable

    from diffsync import DiffSyncModel

    from infrahub_sync.adapter_files.build import BuiltAdapterFile
    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration

NAME = "msgraphsync"
PROJECT = ADAPTER_PROJECTS / NAME
PROJECT_PACKAGE = "infrahub_sync_msgraphsync"
PROJECT_MODULE = f"{PROJECT_PACKAGE}.adapter"
DISTRIBUTION = "infrahub-sync-msgraphsync"
VENDOR_CLIENTS = ("azure-identity", "msgraph-sdk")
# The key that `resolve_runtime_instance` writes into the settings of a registered run.
REGISTERED_MARKER = "_infrahub_sync_registered_context"
# The setting that the adapter code reads and that the declaration leaves out on purpose. A registered
# package always runs with `auth: client_secret`: a block that names a stored credential cannot state a
# setting called `auth`, and the other value, `default`, reads the Azure credentials of the worker.
NOT_FOR_A_REGISTERED_PACKAGE = frozenset({"auth"})
EXAMPLE_CONFIGURATION = REPOSITORY_ROOT / "examples" / "msgraphsync_to_infrahub" / "config.yml"
# The settings that the module `infrahub_sync/adapters/msgraphsync.py` read (its `ALLOWED_SETTINGS`),
# recorded before the module left the Sync package (T071). The project reads these and the released
# secret.
MODULE_SETTINGS = frozenset(
    {
        "auth",
        "client_id",
        "collections",
        "graph_url",
        "max_retries",
        "membership",
        "page_size",
        "select",
        "tenant_id",
        "timeout",
    }
)

# --- The adapter code, read as text --------------------------------------------------------------


def _project_source() -> str:
    return (PROJECT / PROJECT_PACKAGE / "adapter.py").read_text(encoding="utf-8")


def _text_constants(tree: ast.Module) -> dict[str, str]:
    """The module-level names that are assigned one text, such as `ENV_TENANT_ID = "MSGRAPH_TENANT_ID"`."""
    return {
        node.targets[0].id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    }


def _settings_that_the_code_reads(tree: ast.Module) -> set[str]:
    """The setting names that the adapter code reads from the settings mapping, which it calls `raw`.

    A read is `raw.get(<name>)`, or a call of a helper with `raw` and the name as its first two
    arguments, such as `_optional_str(raw, "tenant_id")`. The name is a text, or a module-level
    constant that holds one.
    """
    constants = _text_constants(tree)

    def text(node: ast.expr) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return constants.get(node.id)
        return None

    def is_raw(node: ast.expr) -> bool:
        return isinstance(node, ast.Name) and node.id == "raw"

    read: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name: str | None = None
        if isinstance(node.func, ast.Attribute) and node.func.attr == "get" and is_raw(node.func.value) and node.args:
            name = text(node.args[0])
        elif len(node.args) >= 2 and is_raw(node.args[0]):
            name = text(node.args[1])
        if name is not None:
            read.add(name)
    return read


def _source_declaration() -> AdapterFileDeclaration:
    """The source of the declaration, with a tag and a platform that the build gives a file with compiled code."""
    document = json.loads((PROJECT / DECLARATION_FILE_NAME).read_bytes())
    assert "python_tag" not in document
    assert "platform" not in document
    document["python_tag"] = packaged_provided_libraries().python_tag
    document["platform"] = PLATFORMS[0]
    return parse_declaration(json.dumps(document).encode())


# --- Tests that read the repository only ---------------------------------------------------------


def test_the_project_reads_the_environment_only_outside_a_registered_run() -> None:
    """How the project selects its credentials: it reaches `os.environ` only behind the registered branch."""
    project = _project_source()
    environment_read = "        env: Mapping[str, str] = os.environ if environ is None else environ\n"
    guard = "        if is_registered_context(raw):\n            return cls._from_registered_settings(declared_settings(raw))\n"

    assert project.count("os.environ") == 1
    assert guard + environment_read in project
    assert project.count("DefaultAzureCredential()") == 1
    registered_method = project.split("    def _from_registered_settings(", 1)[1].split("    def _checked(", 1)[0]
    assert "environ" not in registered_method.split('"""', 2)[2]
    assert "if auth != AUTH_CLIENT_SECRET:" in registered_method
    assert "\nfrom ." not in project


def test_the_declaration_parses_and_states_the_facts_of_the_adapter() -> None:
    """The first declaration of the adapter (FR-010), fact by fact."""
    declaration = _source_declaration()

    assert declaration.name == NAME
    assert declaration.version == "1.0.0"
    assert declaration.roles == ("source",)
    assert declaration.allowed_settings == (
        "client_id",
        "client_secret",
        "collections",
        "graph_url",
        "max_retries",
        "membership",
        "page_size",
        "select",
        "tenant_id",
        "timeout",
    )
    assert declaration.credential_setting_paths == ("client_secret",)
    assert declaration.credential_fields.fixed == {"client_secret": "token"}
    assert declaration.credential_fields.by_setting is None
    assert declaration.incremental_extraction is False
    assert declaration.rules == ()
    assert declaration.request_error_modules == ()
    assert declaration.entry.adapter == f"{PROJECT_MODULE}:MsgraphsyncAdapter"
    assert declaration.entry.model == f"{PROJECT_MODULE}:MsgraphsyncModel"
    assert check_sync_versions(declaration, packaged_provided_libraries().sync_version) == ()

    capabilities = declared_capabilities(declaration)
    assert capabilities.adapter_name == NAME
    assert capabilities.roles == frozenset({"source"})
    assert capabilities.allowed_settings == frozenset(declaration.allowed_settings)
    assert capabilities.credential_setting_paths == ("client_secret",)
    assert capabilities.supported_destination_write_operations == frozenset()
    for block in ({}, {"tenant_id": TENANT_ID, "client_id": CLIENT_ID}):
        field_map = declared_credential_field_map(declaration, block)
        assert dict(field_map.settings) == {"client_secret": "token"}
        assert field_map.fields == frozenset({"token"})


def test_the_declaration_names_exactly_the_settings_that_the_adapter_code_reads() -> None:
    """Every allowed setting is read by the code of the project, and the code reads no other setting."""
    declaration = _source_declaration()
    tree = ast.parse(_project_source())
    constants = _text_constants(tree)
    allowed_in_code = next(
        node.value
        for node in tree.body
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "ALLOWED_SETTINGS"
    )
    outside_a_registered_run = set(ast.literal_eval(allowed_in_code))

    assert constants["AUTH_CLIENT_SECRET"] == "client_secret"  # noqa: S105 - the name of a setting
    assert "allowed = (*ALLOWED_SETTINGS, AUTH_CLIENT_SECRET)" in _project_source()
    assert (
        set(declaration.allowed_settings)
        == (outside_a_registered_run | {"client_secret"}) - NOT_FOR_A_REGISTERED_PACKAGE
    )
    assert _settings_that_the_code_reads(tree) == set(declaration.allowed_settings) | NOT_FOR_A_REGISTERED_PACKAGE
    # The package format refuses the name `auth` in a block that names a stored credential, for every adapter.
    assert NOT_FOR_A_REGISTERED_PACKAGE <= CREDENTIAL_SETTING_NAMES
    # The module of the Sync package read the same settings but the secret, which it refused.
    assert outside_a_registered_run == MODULE_SETTINGS
    assert [constants[name] for name in ("ENV_TENANT_ID", "ENV_CLIENT_ID", "ENV_CLIENT_SECRET")] == list(
        declaration.credential_environment_hints
    )


def test_the_declaration_states_incremental_extraction_as_the_code_implements_it() -> None:
    """The rule of `tests/configuration/test_adapter_setting_conformance.py`, applied to the project."""
    declaration = _source_declaration()
    tree = ast.parse(_project_source())
    defined = {node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}

    assert declaration.incremental_extraction == (defined >= {"cursor_tier_for", "list_changed_since"})
    assert not defined & {"cursor_tier_for", "list_changed_since"}


def test_the_sync_package_has_no_module_and_no_declaration_of_this_adapter() -> None:
    """The module left the Sync package (T071), and the declaration of the project is the first one.

    A configuration that names this adapter and uses no adapter version is refused
    (spec 031, T073): the Sync package has no module to fall back on.
    """
    assert not (PACKAGED_ADAPTERS / f"{NAME}.py").exists()
    assert not (PACKAGED_DECLARATION_FILES / f"{NAME}.adapter.json").exists()
    assert PackagedDeclarationSource().get(NAME) is None


def test_sync_releases_a_stored_credential_into_the_setting_that_the_declaration_names(tmp_path: Path) -> None:
    """With the declaration of the project, a released `token` fills `client_secret` and nothing else."""
    infrahub = PACKAGED_DECLARATIONS.get("infrahub")
    assert infrahub is not None
    stated = {"tenant_id": TENANT_ID, "client_id": CLIENT_ID, "membership": "direct"}
    package = parse_configuration_package(
        {
            "format_version": 1,
            "configuration": {
                "name": "from-msgraphsync",
                "source": {"name": NAME, "credential": "entra-application", "settings": dict(stated)},
                "destination": {"name": "infrahub", "settings": {"url": "https://infrahub.invalid"}},
                "schema_mapping": [
                    {
                        "name": "IdentityEmployee",
                        "mapping": "users",
                        "identifiers": ["name"],
                        "fields": [{"name": "name", "mapping": "userPrincipalName"}],
                    }
                ],
            },
        }
    )

    instance = resolve_runtime_instance(
        package,
        directory=str(tmp_path),
        released={"source": {"token": FAKE_SECRET}},
        declarations=InMemoryDeclarationSource([_source_declaration(), infrahub]),
    )

    settings = instance.source.settings
    assert settings is not None
    assert is_registered_context(settings)
    assert {key: value for key, value in settings.items() if key != REGISTERED_MARKER} == {
        **stated,
        "client_secret": FAKE_SECRET,
    }
    # The released secret is among the values that Sync removes from messages and logs.
    assert FAKE_SECRET in collect_secret_values(instance, environ={})


def _example_package() -> dict[str, Any]:
    """The example configuration, as the `configuration` of a configuration package."""
    configuration = yaml.safe_load(EXAMPLE_CONFIGURATION.read_text(encoding="utf-8"))
    return {"format_version": 1, "configuration": configuration}


def test_the_example_is_a_valid_configuration_of_a_package_with_the_declaration_of_the_project(tmp_path: Path) -> None:
    """The example has no `package.yml`, so the tests of the packaged declarations do not read it (see its README).

    Here it is validated with the declaration of the project: no finding, and a released secret fills
    `client_secret`.
    """
    infrahub = PACKAGED_DECLARATIONS.get("infrahub")
    assert infrahub is not None
    declarations = InMemoryDeclarationSource([_source_declaration(), infrahub])
    document = _example_package()
    package = parse_configuration_package(document)
    source = document["configuration"]["source"]

    assert not (EXAMPLE_CONFIGURATION.parent / "package.yml").exists()
    assert collect_findings(package, declarations=declarations) == ()
    validate_package_credentials(package, declarations=declarations)
    # Without the declaration of the project, the Sync package does not accept the same configuration.
    assert collect_findings(package, declarations=PackagedDeclarationSource()) != ()
    assert source["name"] == NAME
    assert source["credential"] == "entra-application"
    assert set(source["settings"]) <= set(_source_declaration().allowed_settings)
    # Placeholders only, and no secret.
    assert (source["settings"]["tenant_id"], source["settings"]["client_id"]) == (TENANT_ID, CLIENT_ID)
    assert "client_secret" not in source["settings"]

    # The declaration does not allow `auth`, so validation refuses the mode that reads ambient credentials.
    ambient = _example_package()
    del ambient["configuration"]["source"]["credential"]
    ambient["configuration"]["source"]["settings"]["auth"] = "default"
    refused = collect_findings(parse_configuration_package(ambient), declarations=declarations)
    assert [(finding.code, finding.severity, finding.location) for finding in refused] == [
        ("undeclared-setting", "error", "/configuration/source/settings/auth")
    ]

    instance = resolve_runtime_instance(
        package,
        directory=str(tmp_path),
        released={"source": {"token": FAKE_SECRET}, "destination": {"token": FAKE_TOKEN}},
        declarations=declarations,
    )
    assert instance.source.settings is not None
    assert instance.source.settings["client_secret"] == FAKE_SECRET
    assert is_registered_context(instance.source.settings)


def test_the_documentation_page_states_each_setting_of_the_declaration_and_is_in_the_sidebar() -> None:
    """FR-010: the adapter has a documentation page, listed with the pages of the other adapters."""
    page = (REPOSITORY_ROOT / "docs" / "docs" / "adapters" / f"{NAME}.mdx").read_text(encoding="utf-8")
    sidebar = (REPOSITORY_ROOT / "docs" / "sidebars.ts").read_text(encoding="utf-8")
    declaration = _source_declaration()

    for setting in (*declaration.allowed_settings, *NOT_FOR_A_REGISTERED_PACKAGE):
        assert f"| `{setting}` |" in page, setting
    assert "A registered package does not state the setting `auth`." in page
    assert "credential: entra-application" in page
    assert "auth 'default' is not available in a registered configuration package" in page
    adapters = sidebar.split("label: 'Adapters'", 1)[1].split("]", 1)[0]
    assert f"'adapters/{NAME}'" in adapters


def test_the_project_states_the_version_of_its_declaration_and_the_two_vendor_clients() -> None:
    """One version, one range of Sync versions, and the two distributions that the documentation names."""
    tomllib = pytest.importorskip("tomllib", reason="reading a pyproject.toml needs Python 3.11")
    project = tomllib.loads((PROJECT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    requirements = {requirement.name: requirement for requirement in map(Requirement, project["dependencies"])}
    source = _source_declaration()

    assert project["name"] == DISTRIBUTION
    assert project["version"] == source.version
    assert sorted(requirements) == ["azure-identity", "infrahub-sync", "msgraph-sdk"]
    assert str(requirements["infrahub-sync"].specifier) == str(Requirement(f"x{source.sync_versions}").specifier)
    assert str(requirements["msgraph-sdk"].specifier) == "<2,>=1.65"
    assert str(requirements["azure-identity"].specifier) == "<2,>=1.27"


def test_the_sync_project_names_neither_the_adapter_project_nor_its_vendor_clients() -> None:
    """The project is no member of a workspace, and the root environment does not get the two clients."""
    root_project = (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    root_lock = (REPOSITORY_ROOT / "uv.lock").read_text(encoding="utf-8")

    for name in (DISTRIBUTION, *VENDOR_CLIENTS):
        assert name not in root_project, name
        assert f'name = "{name}"' not in root_lock, name
    assert "[tool.uv.workspace]" not in root_project
    provided = {library.name for library in packaged_provided_libraries().libraries}
    assert provided.isdisjoint({*VENDOR_CLIENTS, "msgraph-core", "azure-core", "opentelemetry-sdk"})
    assert "opentelemetry-api" in provided


# --- Tests that build the adapter file -----------------------------------------------------------

# The libraries with compiled code that the file carries (research R23). The adapter imports none of
# them when it is loaded, which is why a file for Linux loads on another system in these tests.
COMPILED_LIBRARIES = frozenset({"aiohttp", "frozenlist", "multidict", "propcache", "yarl"})
# Modules of the vendor clients that the adapter imports, each from a different carried library.
CLIENT_MODULES = (
    "azure.core",
    "azure.identity.aio",
    "kiota_abstractions",
    "kiota_authentication_azure",
    "kiota_http",
    "msgraph",
    "msgraph_core",
)
# Modules that the adapter imports and that Sync provides: they must not come from the file.
PROVIDED_MODULES = ("diffsync", "httpx", "jinja2", "structlog")

# The program of the load test. It appends the directory of the unpacked file to the import path, as the
# worker does, imports the adapter, and prints where each module came from.
_LOAD_PROGRAM = """
import importlib
import json
import sys

root, adapter_entry, model_entry, compiled, *names = sys.argv[1:]
sys.path.append(root)
classes = {}
for entry in (adapter_entry, model_entry):
    module_name, _, class_name = entry.partition(":")
    module = importlib.import_module(module_name)
    classes[entry] = [module.__file__, isinstance(getattr(module, class_name, None), type)]
loaded = {name: getattr(sys.modules.get(name), "__file__", None) for name in names}
compiled_loaded = sorted(name for name in sys.modules if name.partition(".")[0] in compiled.split(","))
import opentelemetry
import opentelemetry.sdk.trace
import opentelemetry.trace
print(json.dumps({
    "classes": classes,
    "loaded": loaded,
    "compiled_loaded": compiled_loaded,
    "opentelemetry": getattr(opentelemetry, "__file__", None),
    "opentelemetry.sdk.trace": opentelemetry.sdk.trace.__file__,
    "opentelemetry.trace": opentelemetry.trace.__file__,
}))
"""


def _machine(platform: str) -> str:
    return platform.removeprefix("linux_")


@pytest.fixture(scope="module")
def built(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> BuiltAdapterFile:
    """The adapter file of the project, built once for each platform of the Sync image."""
    platform: str = request.param
    return build_project(NAME, tmp_path_factory.mktemp(f"msgraphsync-{platform}"), platform=platform)


@pytest.fixture(scope="module")
def unpacked(built: BuiltAdapterFile, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The directory that the adapter file is unpacked into, as the worker unpacks it."""
    directory = tmp_path_factory.mktemp("msgraphsync-unpacked") / "file"
    unpack(built.path, directory, DEFAULT_ARCHIVE_LIMITS)
    return directory


@pytest.fixture
def no_vendor_client_in_the_environment() -> None:
    """The tests that import the adapter need an environment without the vendor clients.

    The unpacked file is appended to the import path, so a client of the environment would be imported
    in place of the client that the file carries.
    """
    for module in ("msgraph", "msgraph_core", "kiota_abstractions"):
        assert importlib.util.find_spec(module) is None, (
            f"the environment of the test has {module}: these tests show that the adapter runs on the clients "
            "that the file carries, so run them in the environment of the repository root"
        )


@pytest.mark.network
@pytest.mark.parametrize("built", PLATFORMS, indirect=True)
def test_the_file_passes_the_checks_and_states_the_tag_and_the_platform_of_its_compiled_code(
    built: BuiltAdapterFile, request: pytest.FixtureRequest
) -> None:
    """The checks of registration find nothing for the platform of the file, and refuse it for the other one."""
    platform: str = request.node.callspec.params["built"]
    provided = packaged_provided_libraries()
    view = read_archive(built.path, DEFAULT_ARCHIVE_LIMITS)
    declaration = parse_declaration(view.declaration)

    assert (built.name, built.version) == (NAME, "1.0.0")
    assert (built.python_tag, built.platform) == (provided.python_tag, platform) == ("cp313", platform)
    assert (declaration.python_tag, declaration.platform) == ("cp313", platform)
    assert built.path.name == f"msgraphsync-1.0.0-cp313-{platform}.adapter.zip"
    assert check_sync_versions(declaration, provided.sync_version) == ()
    assert check_libraries(view, declaration, provided, target_of(provided, _machine(platform))) == ()
    (other,) = (candidate for candidate in PLATFORMS if candidate != platform)
    refused = check_libraries(view, declaration, provided, target_of(provided, _machine(other)))
    assert {finding.code for finding in refused} == {"adapter-platform-mismatch"}
    # The file differs from its source only in the two derived fields.
    source = json.loads((PROJECT / DECLARATION_FILE_NAME).read_bytes())
    assert view.declaration is not None
    assert json.loads(view.declaration) == {**source, "python_tag": "cp313", "platform": platform}


@pytest.mark.network
@pytest.mark.parametrize("built", PLATFORMS, indirect=True)
def test_the_size_of_the_file_is_under_the_three_limits(
    built: BuiltAdapterFile, capsys: pytest.CaptureFixture[str], record_property: Callable[[str, object], None]
) -> None:
    """Research R23 measured 31.8 MiB, 17,556 members and 140.6 MiB; the limits are 64 MiB, 40,000 and 256 MiB."""
    limits = DEFAULT_ARCHIVE_LIMITS
    view = read_archive(built.path, limits)
    file_bytes = built.path.stat().st_size
    members = len(view.members)
    with zipfile.ZipFile(built.path) as archive:
        unpacked_bytes = sum(member.file_size for member in archive.infolist())

    measured = (
        f"{built.path.name}: {file_bytes} bytes ({file_bytes / 2**20:.1f} MiB), {members} members, "
        f"{unpacked_bytes} bytes unpacked ({unpacked_bytes / 2**20:.1f} MiB)"
    )
    record_property("measured", measured)
    with capsys.disabled():
        sys.stdout.write(f"\nmeasured {measured}\n")

    assert (limits.max_file_bytes, limits.max_unpacked_bytes, limits.max_members) == (64 * 2**20, 256 * 2**20, 40_000)
    assert view.unpacked_bytes == unpacked_bytes
    assert file_bytes < limits.max_file_bytes, measured
    assert unpacked_bytes < limits.max_unpacked_bytes, measured
    assert members < limits.max_members, measured
    # The measure is the one of a file that carries the Graph client, not of a file with the adapter alone.
    assert members > 10_000, measured
    assert file_bytes > 16 * 2**20, measured


@pytest.mark.network
@pytest.mark.parametrize("built", PLATFORMS, indirect=True)
def test_the_file_carries_the_vendor_clients_and_adds_to_the_namespace_opentelemetry(built: BuiltAdapterFile) -> None:
    """Both clients and what they require are in the file; no carried library is one that Sync provides."""
    provided = packaged_provided_libraries()
    view = read_archive(built.path, DEFAULT_ARCHIVE_LIMITS)
    carried = {canonicalize_name(str(distribution.name)): distribution for distribution in view.distributions}
    provided_names = {canonicalize_name(library.name) for library in provided.libraries}

    assert {DISTRIBUTION, *VENDOR_CLIENTS, "msgraph-core", "azure-core", "microsoft-kiota-http"} <= set(carried)
    assert {"opentelemetry-sdk", "opentelemetry-semantic-conventions"} <= set(carried)
    assert not set(carried) & provided_names
    assert "infrahub-sync" not in carried
    # The compiled libraries state the interpreter and the platform; every other library is `py3` and `any`.
    compiled = {
        name
        for name, distribution in carried.items()
        if any(not tag.endswith("-none-any") for tag in distribution.wheel_tags or ())
    }
    assert compiled == COMPILED_LIBRARIES
    for name in compiled:
        assert all(tag.startswith("cp313-cp313-manylinux") for tag in carried[name].wheel_tags or ()), name
    assert {member.split("/", 1)[0] for member in view.members if member.endswith(".so")} == COMPILED_LIBRARIES
    # Sync provides `opentelemetry-api` under the namespace `opentelemetry`; the file adds two packages to it.
    below = {member.split("/")[1] for member in view.members if member.startswith("opentelemetry/")}
    assert below == {"sdk", "semconv"}
    assert provided.namespace_paths["opentelemetry"].isdisjoint(view.members)


@pytest.mark.network
@pytest.mark.parametrize("built", PLATFORMS, indirect=True)
def test_the_file_states_the_requirements_of_the_project_and_no_path(built: BuiltAdapterFile) -> None:
    """The path of the Sync checkout that development uses is in no member of the file."""
    root = str(REPOSITORY_ROOT).encode()
    with zipfile.ZipFile(built.path) as archive:
        names = archive.namelist()
        metadata = archive.read(f"{PROJECT_PACKAGE}-1.0.0.dist-info/METADATA").decode()
        for name in names:
            content = archive.read(name)
            assert b"file://" not in content or not name.startswith(PROJECT_PACKAGE), name
            assert root not in content, name
    requires = sorted(line.removeprefix("Requires-Dist: ") for line in metadata.splitlines() if "Requires-Dist" in line)

    # The build process writes each requirement of `pyproject.toml` as the project states it.
    assert requires == ["azure-identity>=1.27,<2", "infrahub-sync>=3.0.0a1,<4", "msgraph-sdk>=1.65,<2"]
    assert not any(name.endswith(("direct_url.json", ".pyc", ".pth")) for name in names)
    assert f"{PROJECT_PACKAGE}/adapter.py" in names
    assert not any(name.startswith(("tests/", "bin/")) for name in names)


@pytest.mark.network
@pytest.mark.usefixtures("no_vendor_client_in_the_environment")
@pytest.mark.parametrize("built", PLATFORMS, indirect=True)
def test_a_new_process_loads_the_adapter_and_its_clients_from_the_file(built: BuiltAdapterFile, unpacked: Path) -> None:
    """With the unpacked file appended to the import path, the classes and the vendor clients come from the file."""
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)
    entries = [declaration.entry.adapter, declaration.entry.model]

    completed = subprocess.run(  # noqa: S603 - an argument list, with no shell
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            _LOAD_PROGRAM,
            str(unpacked),
            *entries,
            ",".join(sorted(COMPILED_LIBRARIES)),
            *CLIENT_MODULES,
            *PROVIDED_MODULES,
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    report = json.loads(completed.stdout.splitlines()[-1])
    root = unpacked.resolve()

    def from_the_file(origin: str | None) -> bool:
        return origin is not None and root in Path(origin).resolve().parents

    adapter_file = str((unpacked / PROJECT_PACKAGE / "adapter.py").resolve())
    assert {entry: (str(Path(origin).resolve()), found) for entry, (origin, found) in report["classes"].items()} == (
        dict.fromkeys(entries, (adapter_file, True))
    )
    assert REPOSITORY_ROOT not in root.parents
    for module in CLIENT_MODULES:
        assert from_the_file(report["loaded"][module]), (module, report["loaded"][module])
    for module in PROVIDED_MODULES:
        assert report["loaded"][module] is not None, module
        assert not from_the_file(report["loaded"][module]), (module, report["loaded"][module])
    # No compiled library is imported when the adapter is loaded.
    assert report["compiled_loaded"] == []
    # The namespace `opentelemetry` holds the provided `opentelemetry-api` and the carried `opentelemetry-sdk`.
    assert report["opentelemetry"] is None
    assert from_the_file(report["opentelemetry.sdk.trace"])
    assert not from_the_file(report["opentelemetry.trace"])


# --- The plan from fake Microsoft Graph data (SC-002) --------------------------------------------

ORDER = ["IdentityEmployee", "IdentityGroup"]
GRAPH_HOST = "graph.microsoft.com"
# Placeholder identifiers and a fake secret: no request leaves the process (see `_GraphTransport`).
TENANT_ID = "00000000-0000-0000-0000-000000000000"
CLIENT_ID = "11111111-1111-1111-1111-111111111111"
FAKE_SECRET = "fake-client-secret"  # noqa: S105 - a fake value
FAKE_TOKEN = "fake-access-token"  # noqa: S105 - a fake value
OTHER_TENANT_ID = "99999999-9999-9999-9999-999999999999"
GROUP_ID = "00000000-0000-0000-0000-000000000100"


def _user_id(number: int) -> str:
    return f"00000000-0000-0000-0000-{number:012d}"


class _FakeCredential:
    """An async token credential that returns a fake token, so that no request goes to the sign-in service.

    The Graph client accepts only the class `AccessToken` of the `azure-core` that it imported. That
    library is in the adapter file and not in the environment of the test, so the class is taken from
    the modules that the adapter loaded.
    """

    def __init__(self) -> None:
        self.scopes: list[tuple[str, ...]] = []
        self.closed = False

    async def get_token(self, *scopes: str, **_options: object) -> object:
        self.scopes.append(scopes)
        return sys.modules["azure.core.credentials"].AccessToken(FAKE_TOKEN, 4102444800)

    async def close(self) -> None:
        self.closed = True


class _GraphTransport:
    """Fake Microsoft Graph: an `httpx` transport that answers each GET of a known path with its records.

    The Graph client of the adapter runs as it is: only the transport of `httpx` is replaced, by the
    argument `transport` of the adapter. Any other method, host or path fails the test, so the adapter
    cannot reach a real service. `requested` holds the path and the `$select` of each request.
    """

    def __init__(self, records: dict[str, list[dict[str, Any]]]) -> None:
        self._records = records
        self.requested: list[tuple[str, str | None]] = []
        self.transport = httpx.MockTransport(self._answer)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/v1.0")
        if request.method != "GET" or request.url.host != GRAPH_HOST or path not in self._records:
            pytest.fail(f"the adapter sent {request.method} {request.url}, which has no fake response")
        assert request.headers["Authorization"] == f"Bearer {FAKE_TOKEN}"
        self.requested.append((path, request.url.params.get("$select")))
        return httpx.Response(200, json={"value": self._records[path]})


def _graph_records() -> dict[str, list[dict[str, Any]]]:
    """Three users, of which one is a service account, and one group with three members.

    The entry of `IdentityEmployee` leaves the service account out, so the group names one member that
    is not loaded (the service account) and one that Graph does not return as a user at all: the plan
    keeps the group and leaves both references out.
    """
    return {
        "/users": [
            {"id": _user_id(1), "userPrincipalName": "ada@example.com", "displayName": "Ada Lovelace"},
            {"id": _user_id(2), "userPrincipalName": "grace@example.com", "displayName": "Grace Hopper"},
            {"id": _user_id(3), "userPrincipalName": "svc-backup@example.com", "displayName": "Backup service"},
        ],
        "/groups": [{"id": GROUP_ID, "displayName": "network-admins", "description": "Network administrators"}],
        f"/groups/{GROUP_ID}/members/microsoft.graph.user": [
            {"@odata.type": "#microsoft.graph.user", "id": _user_id(2)},
            {"@odata.type": "#microsoft.graph.user", "id": _user_id(1)},
            {"@odata.type": "#microsoft.graph.user", "id": _user_id(3)},
            {"@odata.type": "#microsoft.graph.user", "id": _user_id(404)},
        ],
    }


def _destination_schema() -> dict[str, Any]:
    """The destination schema record of the two kinds of the plan."""

    def attribute(*, optional: bool = False) -> dict[str, Any]:
        return {"kind": "Text", "optional": optional, "default_value": None, "unique": False, "read_only": False}

    return {
        "IdentityEmployee": {
            "human_friendly_id": ["name__value"],
            "uniqueness_constraints": [],
            "attributes": {"name": attribute(), "display_name": attribute(optional=True)},
            "relationships": {},
        },
        "IdentityGroup": {
            "human_friendly_id": ["name__value"],
            "uniqueness_constraints": [],
            "attributes": {"name": attribute(), "description": attribute(optional=True)},
            "relationships": {
                "members": {
                    "peer": "IdentityEmployee",
                    "cardinality": "many",
                    "optional": True,
                    "kind": "Attribute",
                    "read_only": False,
                }
            },
        },
    }


def _destination_nodes() -> dict[str, list[dict[str, Any]]]:
    """The nodes that Infrahub holds: one user to update and one user that Microsoft Graph lacks."""
    return {
        "IdentityEmployee": [
            {"local_id": "employee-ada", "name": "ada@example.com", "display_name": "A. Lovelace"},
            {"local_id": "employee-left", "name": "left@example.com", "display_name": "Left the company"},
        ],
    }


def _configuration(source_settings: dict[str, Any]) -> SyncInstance:
    """Users with a filter, and groups whose members are references to the users that are loaded."""
    return SyncInstance(
        name="msgraphsync-project-plan",
        directory=".",
        source=SyncAdapter(name=NAME, settings=source_settings),
        destination=SyncAdapter(name="infrahub", settings={"url": "https://infrahub.invalid"}),
        order=list(ORDER),
        schema_mapping=[
            SchemaMappingModel(
                name="IdentityEmployee",
                mapping="users",
                identifiers=["name"],
                filters=[SchemaMappingFilter(field="userPrincipalName", operation="regex", value="^(?!svc-)")],
                fields=[
                    SchemaMappingField(name="name", mapping="userPrincipalName"),
                    SchemaMappingField(name="display_name", mapping="displayName"),
                ],
            ),
            SchemaMappingModel(
                name="IdentityGroup",
                mapping="groups",
                identifiers=["name"],
                fields=[
                    SchemaMappingField(name="name", mapping="displayName"),
                    SchemaMappingField(name="description", mapping="description"),
                    SchemaMappingField(name="members", mapping="members", reference="IdentityEmployee"),
                ],
            ),
        ],
    )


def _registered_settings(**settings: Any) -> dict[str, Any]:  # noqa: ANN401 - any setting value
    """The settings of a registered run, as `resolve_runtime_instance` gives them to the adapter."""
    return {
        "tenant_id": TENANT_ID,
        "client_id": CLIENT_ID,
        "client_secret": FAKE_SECRET,
        REGISTERED_MARKER: True,
        **settings,
    }


def _with_fake_graph(
    adapter_class: Any,  # noqa: ANN401 - a class of the adapter file or of the module, as a base class
    graph: _GraphTransport,
    built_adapters: list[Any],
) -> type:
    """A subclass of the adapter class whose constructor passes the fake transport and the fake credential."""

    class WithFakeGraph(adapter_class):
        def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401 - the arguments of the adapter
            super().__init__(*args, transport=graph.transport, credential=_FakeCredential(), **kwargs)
            built_adapters.append(self)

    return WithFakeGraph


def _row(action: str, resource: str, source_id: str, old_value: str, new_value: str) -> dict[str, Any]:
    """One row of the plan, as `read_plan` returns it; the columns that this plan leaves empty are filled in."""
    return {
        "action": action,
        "resource": resource,
        "source_id": source_id,
        "dest_id": "",
        "attribute": "",
        "old_value": old_value,
        "new_value": new_value,
        "owner": "",
        "skip_reason": "",
        "conflict_class": "",
    }


EXPECTED_FINGERPRINT = "cfd7698da16b6970937fe1b6e27f8faf23958a39aa853508a3730d295cc99605"
"""The plan fingerprint (ADR 0007) of the fake Graph data, recorded from the module of the Sync package.

The module `infrahub_sync/adapters/msgraphsync.py` gave this value, with the clients of the file, before
it was removed. The adapter file must keep giving it: the comparison "module equals file" ends with the
module.
"""

# The plan updates the user that Infrahub holds with another display name, creates the other user, and
# creates the group with the two members that are loaded. The service account is left out by the filter,
# so the plan has no row for it, and the group does not name it. The user that only Infrahub holds gets
# no row: a plan does not delete a node that the source lacks.
EXPECTED_ROWS: tuple[dict[str, Any], ...] = (
    _row(
        "update",
        "IdentityEmployee",
        "ada@example.com",
        '{"display_name": "A. Lovelace"}',
        '{"display_name": "Ada Lovelace"}',
    ),
    _row("create", "IdentityEmployee", "grace@example.com", "", '{"display_name": "Grace Hopper"}'),
    _row(
        "create",
        "IdentityGroup",
        "network-admins",
        "",
        '{"description": "Network administrators", "members": ["ada@example.com", "grace@example.com"]}',
    ),
)


@pytest.mark.network
@pytest.mark.usefixtures("no_vendor_client_in_the_environment")
@pytest.mark.parametrize("built", PLATFORMS, indirect=True)
def test_the_plan_from_fake_graph_data_has_the_recorded_rows_and_fingerprint(
    built: BuiltAdapterFile, unpacked: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SC-002 for Microsoft Graph: the plan of the adapter file, row by row, is the plan that the module gave.

    The adapter of the file is built from the settings of a registered run, while the environment holds
    another tenant ID and no secret: it must take the three values from the settings. It reads a fake
    Microsoft Graph through the Graph client that the file carries.
    """
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)

    def plan(
        adapter_class: type, model_base: type[DiffSyncModel], settings: dict[str, Any], cache: str
    ) -> RecordedPlan:
        return plan_fingerprint_of(
            adapter_class=adapter_class,
            model_base=model_base,
            configuration=_configuration(settings),
            destination_schema=_destination_schema(),
            destination_nodes=_destination_nodes(),
            cache_directory=tmp_path / cache,
            monkeypatch=monkeypatch,
        )

    with classes_of_unpacked_file(unpacked, declaration.entry.adapter, declaration.entry.model) as (adapter, model):
        # The plan of the file: a registered run, with an environment that must not be read.
        monkeypatch.setenv("MSGRAPH_TENANT_ID", OTHER_TENANT_ID)
        monkeypatch.setenv("MSGRAPH_CLIENT_ID", OTHER_TENANT_ID)
        monkeypatch.delenv("MSGRAPH_CLIENT_SECRET", raising=False)
        file_graph = _GraphTransport(_graph_records())
        file_adapters: list[Any] = []
        from_file = plan(_with_fake_graph(adapter, file_graph, file_adapters), model, _registered_settings(), "file")
        (file_adapter,) = file_adapters
        file_settings = file_adapter.settings
        module_of_file = sys.modules[adapter.__module__]
        with pytest.raises(module_of_file.MsgraphConfigError, match="auth 'default' is not available"):
            adapter(
                target="source",
                adapter=SyncAdapter(name=NAME, settings=_registered_settings(auth="default")),
                config=_configuration(_registered_settings(auth="default")),
            )

        assert Path(str(sys.modules["msgraph"].__file__)).resolve().is_relative_to(unpacked.resolve())
    assert PROJECT_MODULE not in sys.modules
    assert "msgraph" not in sys.modules

    # The adapter of the file took its credentials from the settings, not from the environment.
    assert from_file.source_class.__mro__[1].__module__ == PROJECT_MODULE
    assert (file_settings.tenant_id, file_settings.client_id) == (TENANT_ID, CLIENT_ID)
    assert file_settings.client_secret == FAKE_SECRET
    assert file_settings.auth == "client_secret"

    # The adapter sent the requests that the module sent, and asked for the properties that the mapping reads.
    assert file_graph.requested == [
        ("/users", "id,userPrincipalName,displayName"),
        ("/groups", "id,displayName,description"),
        (f"/groups/{GROUP_ID}/members/microsoft.graph.user", "id"),
    ]

    # The rows and the fingerprint of the plan that the module of the Sync package gave, recorded.
    assert _plan_rows(from_file) == list(EXPECTED_ROWS)
    assert from_file.fingerprint == EXPECTED_FINGERPRINT
    # Each request asked the fake credential for a token of the Graph host, and of no other host.
    assert file_adapter._credential.scopes == [(f"https://{GRAPH_HOST}/.default",)] * 3
    assert file_adapter._credential.closed


def _plan_rows(plan: RecordedPlan) -> list[dict[str, Any]]:
    return [dict(row) for row in plan.rows]
