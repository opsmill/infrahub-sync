"""The Webex adapter project: its code, its first declaration and its adapter file (spec 031, SC-002 and FR-010).

The modules `infrahub_sync/adapters/webex.py` and `webex_client.py` left the Sync package with task
T069. Before they left, these tests compared them with the project `adapters/webex/`, whose client
added how a registered run takes its credentials. The values that the modules gave are now literal:
the plan fingerprint, the plan rows, the requests and the settings that the client read.

The first tests read files of the repository only and run in the unit tier. The tests marked
`network` build the adapter file of the project, for which the installer may read the package index.
Run them with:

    uv run pytest -m network tests/adapters_parity/test_webex_project.py

What differs from the parity tests of the other adapters:

- The adapter subclasses the classes of the generic REST API adapter, which is part of the Sync package
  (`infrahub_sync.adapters.genericrestapi`, FR-076), so the file does not carry it.
- The Sync package never had a declaration of this adapter. The declaration of the project is the
  first one (FR-010), so these tests check it against the code of the adapter.
- The client of the project takes the credentials of a registered run from its settings, and reads the
  environment only outside a registered run.
- The source data of the plan is the recorded pages of `tests/fixtures/webex/`. The locations are two
  pages that a `Link` header chains, so this module has its own transport stand-in.
"""

from __future__ import annotations

import ast
import json
import sys
import zipfile
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
import yaml
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from requests.adapters import HTTPAdapter

from infrahub_sync import SchemaMappingField, SchemaMappingModel, SyncAdapter, SyncInstance
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, read_archive, unpack
from infrahub_sync.adapter_files.declaration import (
    DECLARATION_FILE_NAME,
    RELATIVE_MAPPING_ENDPOINTS,
    declared_capabilities,
    declared_credential_field_map,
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
from infrahub_sync.configuration import (
    ConfigurationPackageParseError,
    collect_findings,
    parse_configuration_package,
    validate_package_credentials,
)
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS, PackagedDeclarationSource
from infrahub_sync.configuration.credentials import is_registered_context
from infrahub_sync.configuration.runtime import resolve_runtime_instance
from infrahub_sync.execution import collect_secret_values
from tests.adapters_parity.harness import (
    ADAPTER_PROJECTS,
    PACKAGED_ADAPTERS,
    REPOSITORY_ROOT,
    RecordedPlan,
    build_project,
    classes_of_unpacked_file,
    origins_in_new_process,
    plan_fingerprint_of,
)
from tests.adapters_parity.harness import (
    PACKAGED_DECLARATIONS as PACKAGED_DECLARATION_FILES,
)
from tests.declaration_sources import InMemoryDeclarationSource

if TYPE_CHECKING:
    from pathlib import Path

    from diffsync import DiffSyncModel

    from infrahub_sync.adapter_files.build import BuiltAdapterFile
    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration

NAME = "webex"
DISTRIBUTION = "infrahub-sync-webex"
PACKAGE = "infrahub_sync_webex"
PROJECT = ADAPTER_PROJECTS / NAME
PROJECT_MODULE = f"{PACKAGE}.adapter"
PROJECT_CLIENT_MODULE = f"{PACKAGE}.client"
# The adapter of the Sync package that this adapter is built on (FR-076).
BASE_MODULE = "infrahub_sync.adapters.genericrestapi"

REGISTERED_MARKER = "_infrahub_sync_registered_context"
FIXTURES = REPOSITORY_ROOT / "tests" / "fixtures" / "webex"
EXAMPLE_CONFIGURATION = REPOSITORY_ROOT / "examples" / "webex_to_infrahub" / "config.yml"
# The settings that the code reads and that a registered package does not state. Four name an
# environment variable of the worker. `auth_method` selects the service app, whose three values no
# stored credential can hold, so a registered package always runs with the default, `token`.
ENVIRONMENT_NAME_SETTINGS = frozenset({"token_env", "client_id_env", "client_secret_env", "refresh_token_env"})
NOT_FOR_A_REGISTERED_PACKAGE = ENVIRONMENT_NAME_SETTINGS | {"auth_method"}
CREDENTIAL_SETTINGS = ("token",)
FAKE_TOKEN = "fake-access-token"  # noqa: S105 - a fake value
# The fields of `WebexSettings` in the client of the Sync package, `infrahub_sync/adapters/webex_client.py`,
# recorded before the module was removed: the settings that the client read outside a registered run.
MODULE_SETTINGS = (
    "url",
    "auth_method",
    "token_env",
    "client_id_env",
    "client_secret_env",
    "refresh_token_env",
    "timeout",
    "retries",
    "max_retry_delay",
    "page_size",
    "org_id",
    "params",
    "resources",
)


def _project_client() -> str:
    return (PROJECT / PACKAGE / "client.py").read_text(encoding="utf-8")


def _source_declaration() -> AdapterFileDeclaration:
    """The source of the declaration, with the tag and the platform that the build gives a file with no compiled code."""
    document = json.loads((PROJECT / DECLARATION_FILE_NAME).read_bytes())
    assert "python_tag" not in document
    assert "platform" not in document
    document["python_tag"] = PURE_PYTHON_TAG
    document["platform"] = PURE_PLATFORM
    return parse_declaration(json.dumps(document).encode())


def _pyproject(project: Path = PROJECT) -> dict[str, Any]:
    tomllib = pytest.importorskip("tomllib", reason="reading a pyproject.toml needs Python 3.11")
    return tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))


def _settings_fields(tree: ast.Module) -> list[str]:
    """The names of the fields of the class `WebexSettings`: the settings that the client reads."""
    settings = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "WebexSettings")
    return [
        node.target.id
        for node in settings.body
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
    ]


def _module_value(tree: ast.Module, name: str) -> Any:  # noqa: ANN401 - the value of a literal
    """The value of the module-level literal that is assigned to ``name``."""
    for node in tree.body:
        target = node.target if isinstance(node, ast.AnnAssign) else getattr(node, "targets", [None])[0]
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and getattr(target, "id", None) == name and node.value:
            return ast.literal_eval(node.value)
    pytest.fail(f"the module assigns no literal to {name}")


# --- Tests that read the repository only ---------------------------------------------------------


def test_the_sync_package_has_no_module_and_no_declaration_of_this_adapter() -> None:
    """The modules left the Sync package (T069), and the declaration of the project is the first one.

    A configuration that names this adapter and uses no adapter version is refused
    (spec 031, T073): the Sync package has no module to fall back on. The adapter imports its
    base classes from the generic REST API adapter of the Sync package (FR-076), and its client from this
    project.
    """
    project = (PROJECT / PACKAGE / "adapter.py").read_text(encoding="utf-8")

    assert not (PACKAGED_ADAPTERS / f"{NAME}.py").exists()
    assert not (PACKAGED_ADAPTERS / "webex_client.py").exists()
    assert not (PACKAGED_DECLARATION_FILES / f"{NAME}.adapter.json").exists()
    assert PackagedDeclarationSource().get(NAME) is None
    assert f"from {BASE_MODULE} import GenericrestapiAdapter, GenericrestapiModel\n" in project
    assert "infrahub_sync_genericrestapi" not in project
    assert f"from {PROJECT_CLIENT_MODULE} import WebexClient, WebexHTTPError, WebexResource\n" in project
    assert "from infrahub_sync.adapters.utils import get_value\n" in project
    assert "\nfrom ." not in project


def test_the_client_reads_the_environment_only_outside_a_registered_run() -> None:
    """In a registered run the client reaches no read of the environment.

    The client still imports the shared helper `RestApiClient` of the Sync package, which stays there.
    """
    project = _project_client()

    assert project.count("os.environ") == 1
    assert "from infrahub_sync.adapters.rest_api_client import RestApiClient\n" in project
    assert "from infrahub_sync.configuration.credentials import declared_settings, is_registered_context\n" in project
    assert "\nfrom ." not in project
    # The four reads of a credential are behind the branch of a registered run.
    selection = project.split("        if registered:\n            self._token = released_token\n", 1)[1]
    selection = selection.split("        self.request_count = 0\n", 1)[0]
    assert selection.count("environment_value(") == 4
    assert '        elif self.options.auth_method == "token":\n' in selection
    # `resolve_environment` reads a variable for an `{env: ...}` reference only, and a registered run refuses one.
    helper = project.split("def registered_token(", 1)[1].split("class WebexHTTPError(", 1)[0]
    assert "if has_environment_reference(declared):" in helper
    assert "os." not in helper
    assert "environment_value(" not in helper
    assert "resolve_environment(" not in helper


def test_the_declaration_parses_and_states_the_facts_of_the_adapter() -> None:
    """The first declaration of the adapter (FR-010), fact by fact."""
    declaration = _source_declaration()

    assert declaration.name == NAME
    assert declaration.version == "1.0.0"
    assert declaration.roles == ("source",)
    assert declaration.allowed_settings == (
        "max_retry_delay",
        "org_id",
        "page_size",
        "params",
        "resources",
        "retries",
        "timeout",
        "token",
        "url",
    )
    assert declaration.credential_setting_paths == CREDENTIAL_SETTINGS
    assert declaration.credential_fields.fixed == {"token": "token"}
    assert declaration.credential_fields.by_setting is None
    assert declaration.incremental_extraction is False
    assert declaration.rules == (RELATIVE_MAPPING_ENDPOINTS,)
    assert declaration.request_error_modules == ()
    assert declaration.entry.adapter == f"{PROJECT_MODULE}:WebexAdapter"
    assert declaration.entry.model == f"{PROJECT_MODULE}:WebexModel"
    assert check_sync_versions(declaration, packaged_provided_libraries().sync_version) == ()

    capabilities = declared_capabilities(declaration)
    assert capabilities.adapter_name == NAME
    assert capabilities.roles == frozenset({"source"})
    assert capabilities.allowed_settings == frozenset(declaration.allowed_settings)
    assert capabilities.supported_destination_write_operations == frozenset()
    assert capabilities.credential_setting_paths == CREDENTIAL_SETTINGS
    for block in ({}, {"page_size": 50}):
        field_map = declared_credential_field_map(declaration, block)
        assert dict(field_map.settings) == {"token": "token"}
        assert field_map.fields == frozenset({"token"})


def test_the_declaration_names_only_settings_that_the_adapter_code_reads() -> None:
    """Every allowed setting is read by the code of the project, and the code reads five settings more."""
    declaration = _source_declaration()
    client = _project_client()
    tree = ast.parse(client)
    fields = set(_settings_fields(tree))
    released = {_module_value(tree, "REGISTERED_CREDENTIAL_SETTING")}

    # The settings that the client reads outside a registered run are the fields of `WebexSettings`,
    # which the client of the Sync package read too.
    assert _settings_fields(tree) == list(MODULE_SETTINGS)
    assert set(_module_value(tree, "ENVIRONMENT_NAME_SETTINGS")) == ENVIRONMENT_NAME_SETTINGS
    assert fields >= NOT_FOR_A_REGISTERED_PACKAGE
    assert not released & fields
    assert set(declaration.allowed_settings) == (fields - NOT_FOR_A_REGISTERED_PACKAGE) | released
    assert set(declaration.credential_setting_paths) == set(declaration.credential_fields.fixed) == released
    # A registered run has the default of `auth_method`, and the client refuses the other value.
    assert 'auth_method: Literal["token", "service_app"] = "token"' in client
    assert 'if declared.get("auth_method") == "service_app":' in client
    # The hints are the default variables that the client reads outside a registered run.
    defaults = {
        node.target.id: node.value.value
        for node in ast.walk(tree)
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id in ENVIRONMENT_NAME_SETTINGS
        and isinstance(node.value, ast.Constant)
    }
    assert [defaults[name] for name in ("token_env", "client_id_env", "client_secret_env", "refresh_token_env")] == (
        list(declaration.credential_environment_hints)
    )


def test_the_declaration_states_incremental_extraction_as_the_code_implements_it() -> None:
    """The rule of `tests/configuration/test_adapter_setting_conformance.py`, applied to the project."""
    declaration = _source_declaration()
    defined: set[str] = set()
    for module in ("adapter.py", "client.py"):
        tree = ast.parse((PROJECT / PACKAGE / module).read_text(encoding="utf-8"))
        defined |= {node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}

    assert declaration.incremental_extraction == (defined >= {"cursor_tier_for", "list_changed_since"})
    assert not defined & {"cursor_tier_for", "list_changed_since"}


def _package(source: dict[str, Any], mapping: str = "/v1/devices") -> dict[str, Any]:
    return {
        "format_version": 1,
        "configuration": {
            "name": "from-webex",
            "source": {"name": NAME, **source},
            "destination": {"name": "infrahub", "settings": {"url": "https://infrahub.invalid"}},
            "schema_mapping": [
                {
                    "name": "WebexDevice",
                    "mapping": mapping,
                    "identifiers": ["webex_id"],
                    "fields": [{"name": "webex_id", "mapping": "id"}],
                }
            ],
        },
    }


def _declarations() -> InMemoryDeclarationSource:
    infrahub = PACKAGED_DECLARATIONS.get("infrahub")
    assert infrahub is not None
    return InMemoryDeclarationSource([_source_declaration(), infrahub])


def test_sync_releases_a_stored_credential_into_the_setting_that_the_declaration_names(tmp_path: Path) -> None:
    """With the declaration of the project, a released `token` fills the setting `token` and nothing else."""
    stated = {"page_size": 50, "org_id": "invented-org-a"}
    package = parse_configuration_package(_package({"credential": "webex-token", "settings": dict(stated)}))
    declarations = _declarations()

    assert collect_findings(package, declarations=declarations) == ()
    validate_package_credentials(package, declarations=declarations)
    instance = resolve_runtime_instance(
        package, directory=str(tmp_path), released={"source": {"token": FAKE_TOKEN}}, declarations=declarations
    )

    settings = instance.source.settings
    assert settings is not None
    assert is_registered_context(settings)
    assert {key: value for key, value in settings.items() if key != REGISTERED_MARKER} == {
        **stated,
        "token": FAKE_TOKEN,
    }
    # The released token is among the values that Sync removes from messages and logs.
    assert FAKE_TOKEN in collect_secret_values(instance, environ={})


def test_validation_refuses_what_a_registered_package_cannot_state() -> None:
    """A setting that the declaration leaves out, a token in the package, and a `mapping` that is not a relative path."""
    declarations = _declarations()

    def findings(document: dict[str, Any]) -> list[tuple[str, str, str]]:
        found = collect_findings(parse_configuration_package(document), declarations=declarations)
        return [(finding.code, finding.severity, finding.location) for finding in found]

    assert findings(_package({"credential": "webex-credential", "settings": {}})) == []
    # The settings of the environment, `auth_method` with either value, and the settings of the service app.
    for name in (*sorted(NOT_FOR_A_REGISTERED_PACKAGE), "client_id", "client_secret", "refresh_token"):
        for value in ("token", "service_app"):
            assert findings(_package({"credential": "webex-credential", "settings": {name: value}})) == [
                ("undeclared-setting", "error", f"/configuration/source/settings/{name}")
            ], name
    # A package cannot state the token itself, with a stored credential or without one.
    assert findings(_package({"settings": {"token": "stated-in-the-package"}})) == [
        ("inline-credential-value", "error", "/configuration/source/settings/token")
    ]
    with pytest.raises(ConfigurationPackageParseError, match="/configuration/source/settings/token"):
        parse_configuration_package(
            _package({"credential": "webex-credential", "settings": {"token": "stated-in-the-package"}})
        )
    for mapping in ("https://other.invalid/v1/devices", "//other.invalid/v1/devices", "/v1/devices?type=desk"):
        assert findings(_package({"credential": "webex-credential", "settings": {}}, mapping)) == [
            ("unsafe-rest-request-endpoint", "error", "/configuration/schema_mapping/0/mapping")
        ]


def _example_package() -> dict[str, Any]:
    """The example configuration, as the `configuration` of a configuration package."""
    configuration = yaml.safe_load(EXAMPLE_CONFIGURATION.read_text(encoding="utf-8"))
    return {"format_version": 1, "configuration": configuration}


def test_the_example_is_a_valid_configuration_of_a_package_with_the_declaration_of_the_project(tmp_path: Path) -> None:
    """The example has no `package.yml`, so the tests of the packaged declarations do not read it (see its README).

    Here it is validated with the declaration of the project: no finding, and a released token fills `token`.
    """
    declarations = _declarations()
    document = _example_package()
    package = parse_configuration_package(document)
    source = document["configuration"]["source"]

    assert not (EXAMPLE_CONFIGURATION.parent / "package.yml").exists()
    assert collect_findings(package, declarations=declarations) == ()
    validate_package_credentials(package, declarations=declarations)
    # Without the declaration of the project, the Sync package does not accept the same configuration.
    assert collect_findings(package, declarations=PackagedDeclarationSource()) != ()
    assert source["name"] == NAME
    assert source["credential"] == "webex-token"
    assert set(source["settings"]) <= set(_source_declaration().allowed_settings)
    # No secret, and no setting that a stored credential fills.
    assert not set(source["settings"]) & set(CREDENTIAL_SETTINGS)

    instance = resolve_runtime_instance(
        package,
        directory=str(tmp_path),
        released={"source": {"token": FAKE_TOKEN}, "destination": {"token": "fake-infrahub-token"}},
        declarations=declarations,
    )
    assert instance.source.settings is not None
    assert instance.source.settings["token"] == FAKE_TOKEN
    assert is_registered_context(instance.source.settings)


def test_the_documentation_page_states_each_setting_of_the_declaration_and_is_in_the_sidebar() -> None:
    """FR-010: the adapter has a documentation page, listed with the pages of the other adapters."""
    page = (REPOSITORY_ROOT / "docs" / "docs" / "adapters" / f"{NAME}.mdx").read_text(encoding="utf-8")
    sidebar = (REPOSITORY_ROOT / "docs" / "sidebars.ts").read_text(encoding="utf-8")
    declaration = _source_declaration()
    client = _project_client()

    for setting in declaration.allowed_settings:
        assert f"| `{setting}` |" in page, setting
    for setting in NOT_FOR_A_REGISTERED_PACKAGE:
        assert f"`{setting}`" in page, setting
    assert "credential: webex-token" in page
    # The page quotes the messages of the client.
    assert "Webex: the registered package gives no value for the setting token; name a stored credential" in page
    assert '"Webex: the registered package gives no value for the setting token; "' in client
    assert "Webex: auth_method service_app is not available in a registered configuration package: " in page
    assert '"Webex: auth_method service_app is not available in a registered configuration package: "' in client
    assert "Webex: an env reference is not available in a registered configuration package; " in page
    assert '"Webex: an env reference is not available in a registered configuration package; "' in client
    adapters = sidebar.split("label: 'Adapters'", 1)[1].split("]", 1)[0]
    assert f"'adapters/{NAME}'" in adapters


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
    assert built.path.name == "webex-1.0.0-py3-any.adapter.zip"
    assert declaration == _source_declaration()
    assert check_sync_versions(declaration, provided.sync_version) == ()
    for machine in ("x86_64", "aarch64"):
        assert check_libraries(view, declaration, provided, target_of(provided, machine)) == ()


@pytest.mark.network
def test_the_file_carries_the_adapter_alone(built: BuiltAdapterFile) -> None:
    """One distribution: the adapter with its client. The generic REST API adapter is part of Sync (FR-076)."""
    view = read_archive(built.path, DEFAULT_ARCHIVE_LIMITS)
    carried = sorted(canonicalize_name(str(distribution.name)) for distribution in view.distributions)
    top_level = sorted({member.split("/", 1)[0] for member in view.members if "/" in member})

    assert carried == [DISTRIBUTION]
    assert top_level == [PACKAGE, f"{PACKAGE}-1.0.0.dist-info"]
    with zipfile.ZipFile(built.path) as archive:
        # Each module of the file is the module of the project, byte for byte.
        for module in ("adapter.py", "client.py"):
            assert archive.read(f"{PACKAGE}/{module}") == (PROJECT / PACKAGE / module).read_bytes()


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
def test_a_new_process_loads_the_adapter_the_client_and_the_base_classes_from_the_file(
    built: BuiltAdapterFile, unpacked: Path
) -> None:
    """With the unpacked file appended to the import path, three classes come from the file, and the base
    classes from the generic REST API adapter of the Sync package (FR-076)."""
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)
    own = [declaration.entry.adapter, declaration.entry.model]
    client = [f"{PROJECT_CLIENT_MODULE}:WebexClient"]
    base = [f"{BASE_MODULE}:GenericrestapiAdapter", f"{BASE_MODULE}:GenericrestapiModel"]

    origins = origins_in_new_process(unpacked, [*own, *client, *base])

    own_origin = (unpacked / PACKAGE / "adapter.py").resolve()
    client_origin = (unpacked / PACKAGE / "client.py").resolve()
    base_origin = (PACKAGED_ADAPTERS / "genericrestapi.py").resolve()
    assert origins == {
        **dict.fromkeys(own, (own_origin, True)),
        **dict.fromkeys(client, (client_origin, True)),
        **dict.fromkeys(base, (base_origin, True)),
    }
    for origin in (own_origin, client_origin):
        assert REPOSITORY_ROOT not in origin.parents


# --- The plan from the recorded pages (SC-002) ---------------------------------------------------

ORDER = ["WebexLocation", "WebexWorkspace", "WebexDevice"]
SOURCE_URL = "https://webex.invalid"
SECOND_PAGE = "recorded-page-2"

EXPECTED_FINGERPRINT = "c9913c524e2efa6e550663122649e72d20f7f3ea854dfb5b81cb30fd568c51de"
"""The plan fingerprint (ADR 0007) of the recorded pages, recorded from the modules of the Sync package.

The modules `infrahub_sync/adapters/webex.py` and `webex_client.py` gave this value. The adapter file
must keep giving it once the modules are removed, with the token from the environment and with the
token that Sync releases in a registered run.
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


def _device_value(number: int) -> str:
    """The new value of the recorded device `device-<number>`: the even devices are in `workspace-1`."""
    return (
        '{"connection_status": "connected", '
        f'"ip_address": "192.0.2.{number + 1}", '
        '"model": "Example Room Device", '
        f'"name": "Example device {number:02d}", '
        f'"serial_number": "INVENTED{number:04d}", '
        '"software": "ExampleOS 1.0", '
        f'"workspace": "workspace-{1 + number % 2}"}}'
    )


_EXPECTED_ROW_VALUES = (
    (
        "update",
        "WebexLocation",
        "location-1",
        "",
        "",
        '{"name": "Old name of the headquarters"}',
        '{"name": "Example headquarters"}',
        "",
        "",
        "",
    ),
    (
        "create",
        "WebexLocation",
        "location-unmatched",
        "",
        "",
        "",
        '{"name": "Example unassigned location"}',
        "",
        "",
        "",
    ),
    (
        "create",
        "WebexWorkspace",
        "workspace-1",
        "",
        "",
        "",
        '{"location": "location-1", "name": "DE/Berlin/HQ1/A1.01"}',
        "",
        "",
        "",
    ),
    (
        "create",
        "WebexWorkspace",
        "workspace-2",
        "",
        "",
        "",
        '{"location": "location-2", "name": "DE/Berlin/ANNEX/B2.02"}',
        "",
        "",
        "",
    ),
    (
        "create",
        "WebexWorkspace",
        "workspace-desk",
        "",
        "",
        "",
        '{"location": "location-1", "name": "Example desk"}',
        "",
        "",
        "",
    ),
    (
        "create",
        "WebexWorkspace",
        "workspace-other",
        "",
        "",
        "",
        '{"location": "location-1", "name": "Example space"}',
        "",
        "",
        "",
    ),
    *(
        ("create", "WebexDevice", f"device-{number:02d}", "", "", "", _device_value(number), "", "", "")
        for number in range(25)
    ),
)
EXPECTED_ROWS = tuple(dict(zip(_ROW_COLUMNS, values, strict=True)) for values in _EXPECTED_ROW_VALUES)
"""The rows of the plan of the recorded pages, recorded from the modules of the Sync package.

`location-2` is the same on both sides and has no row; `location-closed` is not in the source and
has none either.
"""
EXPECTED_REQUESTS = [
    "/v1/locations?max=100",
    f"/v1/locations?after={SECOND_PAGE}&max=100",
    "/v1/workspaces?max=100",
    "/v1/devices?max=100",
]
"""The requests in the order the adapter sends them: both pages of the locations, then the workspaces and
the devices."""


def _recorded(name: str) -> Any:  # noqa: ANN401 - a JSON document
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _answer_webex(monkeypatch: pytest.MonkeyPatch, expected_token: str) -> list[str]:
    """Make each request of `requests` return the recorded Webex page of its path, and return the list of requests.

    The locations are two recorded pages: the first response has a `Link` header that names the second
    one, as Webex chains pages. A request with another method, another path or another credential
    fails the test, so the adapter cannot reach a real service. `harness.answer_requests` sets no
    response header, which is why this module has its own stand-in.
    """
    requested: list[str] = []
    pages = {"/v1/workspaces": _recorded("workspaces.json"), "/v1/devices": _recorded("devices.json")}

    def send(_self: HTTPAdapter, request: requests.PreparedRequest, **_options: Any) -> requests.Response:  # noqa: ANN401
        parts = urlsplit(str(request.url))
        query = parse_qs(parts.query)
        requested.append(f"{parts.path}?{parts.query}")
        if request.method != "GET" or parts.netloc != urlsplit(SOURCE_URL).netloc:
            pytest.fail(f"the adapter sent {request.method} {request.url}, which has no recorded response")
        assert request.headers["Authorization"] == f"Bearer {expected_token}"
        response = requests.Response()
        response.status_code = 200
        response.headers["Content-Type"] = "application/json"
        if parts.path == "/v1/locations" and query.get("after") == [SECOND_PAGE]:
            body = _recorded("locations-page-2.json")
        elif parts.path == "/v1/locations":
            body = _recorded("locations-page-1.json")
            response.headers["Link"] = f'<{SOURCE_URL}/v1/locations?after={SECOND_PAGE}>; rel="next"'
        elif parts.path in pages:
            body = pages[parts.path]
        else:
            pytest.fail(f"the adapter sent GET {request.url}, which has no recorded response")
        response._content = json.dumps(body).encode()
        response.url = str(request.url)
        response.request = request
        return response

    monkeypatch.setattr(HTTPAdapter, "send", send)
    return requested


def _destination_schema() -> dict[str, Any]:
    """The destination schema record of the three kinds of the recorded fixture schema."""

    def attribute(*, optional: bool = False) -> dict[str, Any]:
        return {"kind": "Text", "optional": optional, "default_value": None, "unique": False, "read_only": False}

    def relationship(peer: str) -> dict[str, Any]:
        return {"peer": peer, "cardinality": "one", "optional": True, "kind": "Attribute", "read_only": False}

    record: dict[str, Any] = {}
    for node in _recorded("schema.json")["nodes"]:
        record[f"{node['namespace']}{node['name']}"] = {
            "human_friendly_id": ["webex_id__value"],
            "uniqueness_constraints": [],
            "attributes": {item["name"]: attribute(optional=item["optional"]) for item in node["attributes"]},
            "relationships": {item["name"]: relationship(item["peer"]) for item in node["relationships"]},
        }
    return record


def _configuration(settings: dict[str, Any]) -> SyncInstance:
    """The mapping of the example: locations, workspaces that name a location, devices that name a workspace."""

    def field(name: str, mapping: str | None = None, *, reference: str | None = None) -> SchemaMappingField:
        return SchemaMappingField(name=name, mapping=mapping or name, reference=reference)

    def entry(kind: str, resource: str, fields: list[SchemaMappingField]) -> SchemaMappingModel:
        return SchemaMappingModel(name=kind, mapping=resource, identifiers=["webex_id"], fields=fields)

    return SyncInstance(
        name="webex-project-parity",
        directory=".",
        source=SyncAdapter(name=NAME, settings={"url": SOURCE_URL, **settings}),
        destination=SyncAdapter(name="infrahub", settings={"url": "https://infrahub.invalid"}),
        order=list(ORDER),
        schema_mapping=[
            entry("WebexLocation", "/v1/locations", [field("webex_id", "id"), field("name")]),
            entry(
                "WebexWorkspace",
                "/v1/workspaces",
                [
                    field("webex_id", "id"),
                    field("name", "displayName"),
                    field("location", "locationId", reference="WebexLocation"),
                ],
            ),
            entry(
                "WebexDevice",
                "/v1/devices",
                [
                    field("webex_id", "id"),
                    field("name", "displayName"),
                    field("serial_number", "serial"),
                    field("model", "product"),
                    field("software"),
                    field("ip_address", "ip"),
                    field("connection_status", "connectionStatus"),
                    field("workspace", "workspaceId", reference="WebexWorkspace"),
                ],
            ),
        ],
    )


def _destination_nodes() -> dict[str, list[dict[str, Any]]]:
    """The nodes that Infrahub holds: one to update, one that is the same, one that the source lacks."""
    return {
        "WebexLocation": [
            {"local_id": "node-location-1", "webex_id": "location-1", "name": "Old name of the headquarters"},
            {"local_id": "node-location-2", "webex_id": "location-2", "name": "Example annex"},
            {"local_id": "node-location-9", "webex_id": "location-closed", "name": "Not in the source"},
        ],
    }


@pytest.mark.network
def test_the_plan_from_the_recorded_pages_is_the_recorded_plan_of_the_package_modules(
    built: BuiltAdapterFile, unpacked: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SC-002 for Webex: the adapter file gives the plan rows and fingerprint that the modules of the package gave.

    The two plans come from the same recorded pages and the same nodes of the destination. The adapter
    class is built by its constructor, with its own client class: only the transport of `requests` is
    replaced. The first plan takes the token from the environment, as direct use does. The second plan
    is a registered run: the token is in the settings, as Sync releases it, and the environment holds
    another one.
    """
    declaration = parse_declaration(read_archive(built.path, DEFAULT_ARCHIVE_LIMITS).declaration)

    def plan(
        adapter_class: type, model_base: type[DiffSyncModel], cache: str, settings: dict[str, Any]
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

    monkeypatch.setenv("WEBEX_TOKEN", "token-of-the-environment")
    requested = _answer_webex(monkeypatch, "token-of-the-environment")
    with classes_of_unpacked_file(unpacked, declaration.entry.adapter, declaration.entry.model) as (adapter, model):
        adapter_file = sys.modules[adapter.__module__].__file__
        assert adapter_file is not None
        assert str(adapter_file) == str((unpacked / PACKAGE / "adapter.py").resolve())
        # The client of the file's classes is the one of the file; the base classes are those of Sync.
        sync_base = sys.modules[BASE_MODULE]
        carried_client = sys.modules[PROJECT_CLIENT_MODULE]
        assert str(sync_base.__file__) == str((PACKAGED_ADAPTERS / "genericrestapi.py").resolve())
        assert str(carried_client.__file__) == str((unpacked / PACKAGE / "client.py").resolve())
        assert issubclass(adapter, sync_base.GenericrestapiAdapter)
        from_file = plan(adapter, model, "file", {})
        requests_of_file = list(requested)

        _answer_webex(monkeypatch, FAKE_TOKEN)
        registered = plan(adapter, model, "registered", {REGISTERED_MARKER: True, "token": FAKE_TOKEN})
    assert PROJECT_MODULE not in sys.modules
    assert PROJECT_CLIENT_MODULE not in sys.modules

    assert from_file.source_class.__module__ == PROJECT_MODULE
    assert from_file.fingerprint == EXPECTED_FINGERPRINT
    assert from_file.rows == EXPECTED_ROWS
    assert registered.fingerprint == EXPECTED_FINGERPRINT
    assert registered.rows == EXPECTED_ROWS
    assert requests_of_file == EXPECTED_REQUESTS
    # The exact actions of the plan, by kind and action.
    actions = sorted((row["resource"], row["action"], row["source_id"]) for row in from_file.rows)
    assert actions == [
        *(("WebexDevice", "create", f"device-{number:02d}") for number in range(25)),
        ("WebexLocation", "create", "location-unmatched"),
        ("WebexLocation", "update", "location-1"),
        ("WebexWorkspace", "create", "workspace-1"),
        ("WebexWorkspace", "create", "workspace-2"),
        ("WebexWorkspace", "create", "workspace-desk"),
        ("WebexWorkspace", "create", "workspace-other"),
    ]
