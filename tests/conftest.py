"""Session-wide test setup that must run before any plugin's session start.

The `infrahub-testcontainers` package registers a pytest plugin that builds a host
profile in `pytest_sessionstart` and calls `psutil.cpu_freq()` without a guard
(`infrahub_testcontainers/host.py`). On macOS arm64 that call fails inside psutil's
macOS backend -- with psutil 7.2 as `SystemError: <built-in function cpu_freq>
returned a result with an exception set`, with older releases as `RuntimeError` --
and pytest stops with an INTERNALERROR before it collects a single test.

The plugin stays enabled. Instead, `psutil.cpu_freq` reports the frequency as
unavailable when it fails: `get_system_stats` already writes `None` for the three
frequency fields when the call returns a false value, and no test reads them.

This conftest sits at the root of `testpaths`, so pytest loads it as an initial
conftest while it parses the configuration, before `pytest_sessionstart` runs. The
patch is therefore in place when the plugin first calls `cpu_freq`.

psutil is only a transitive dependency of `infrahub-testcontainers`; without it the
plugin is absent too, so a missing psutil leaves nothing to patch.
"""

from __future__ import annotations

import importlib
import logging
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import MappingProxyType, ModuleType
from typing import TYPE_CHECKING, Any, ParamSpec, TypeVar

import pytest

if TYPE_CHECKING:
    from infrahub_sync.adapter_files.declaration import AdapterDeclaration

P = ParamSpec("P")
R = TypeVar("R")

# The failures psutil raises when the platform cannot report a CPU frequency.
CPU_FREQ_FAILURES: tuple[type[Exception], ...] = (
    RuntimeError,
    SystemError,
    OSError,
    NotImplementedError,
    AttributeError,
)


def cpu_freq_or_none(original: Callable[P, R]) -> Callable[P, R | None]:
    """Wrap `original` so that a known psutil failure returns None instead of raising."""

    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R | None:
        try:
            return original(*args, **kwargs)
        except CPU_FREQ_FAILURES:
            return None

    return wrapper


def patch_cpu_freq(module: ModuleType) -> None:
    """Replace `module.cpu_freq` with a wrapper that returns None on a known failure.

    The replacement is written into the module's namespace, so the type check does not compare
    it with psutil's own signature, whose return type does not allow None.
    """
    namespace = vars(module)
    namespace["cpu_freq"] = cpu_freq_or_none(namespace["cpu_freq"])


try:
    # Imported by name: the Python 3.10 profile has no psutil, so a static import would not
    # resolve there, while on 3.11+ a suppression for it would be unused.
    psutil = importlib.import_module("psutil")
except ImportError:  # pragma: no cover -- without psutil the plugin is not installed either
    pass
else:
    # psutil's own `cpu_freq` returns None on some platforms too, so callers already handle it.
    patch_cpu_freq(psutil)


@pytest.fixture(autouse=True)
def restore_package_log_handlers() -> Iterator[None]:
    """Remove the handlers a test adds to the `infrahub_sync` logger, and restore its level.

    A test that runs the CLI through `CliRunner` calls `cli._setup_logging`, which adds a
    `StreamHandler` bound to the runner's stderr. The runner closes that stream when the call
    ends, so without this fixture every later `infrahub_sync` log record prints a
    "Logging error" traceback. In CI that output slowed the unit jobs past their timeout.
    """
    package_logger = logging.getLogger("infrahub_sync")
    handlers = list(package_logger.handlers)
    level = package_logger.level
    yield
    for handler in list(package_logger.handlers):
        if handler not in handlers:
            package_logger.removeHandler(handler)
    # `configure_service_logging` and the CLI set the package logger's level; a level left
    # behind would decide which records a later test's `caplog` receives.
    package_logger.setLevel(level)


SAMPLE_ADAPTER_PROJECTS = Path(__file__).parent / "fixtures" / "adapter_projects" / "sample"
SAMPLE_ADAPTER_VERSIONS = ("1.0.0", "1.1.0")


@pytest.fixture(scope="session")
def sample_adapter_files(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Build the adapter file of each version of the test adapter, and return the paths by version.

    The keys are `"1.0.0"` and `"1.1.0"`. Each value is the path of a file named
    `sample-<version>-py3-any.adapter.zip`, built by `build_adapter_file` from
    `tests/fixtures/adapter_projects/sample/<version>/`. The files are built once in a test session,
    or once in each worker process of pytest-xdist; two builds of one project give the same bytes,
    so every worker has the same files. A test reads the files and does not change them.

    The one build code builds them (T174): the test adapter requires no library, so the download
    step reads no package index and the build runs offline; it still needs the program `uv`. No build
    backend runs. The fixture fails, and does not skip, when a file cannot be built.
    """
    # Imported here, so that a test session that builds no adapter file does not import the module.
    from infrahub_sync.adapter_files.build import AdapterBuildError, build_adapter_file

    output = tmp_path_factory.mktemp("sample-adapter-files")
    try:
        return {
            version: build_adapter_file(SAMPLE_ADAPTER_PROJECTS / version, output).path
            for version in SAMPLE_ADAPTER_VERSIONS
        }
    except AdapterBuildError as error:
        pytest.fail("the test adapter file cannot be built:\n" + "\n".join(error.lines()))


@pytest.fixture(autouse=True)
def project_declarations_for_examples(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the tests the declarations of the adapter projects without registering an adapter file.

    NetBox is the example source adapter of most tests of configurations, runs and schedules, and
    Nautobot of some. In a deployment, the declaration of a source adapter comes from a registered
    version of its adapter file only: a source with no registered version is refused with
    `missing-adapter` (spec 031, T073). These tests do not register one, so for each test:

    - the declaration source that the Sync package passes by default (`PACKAGED_DECLARATIONS`)
      also answers for each adapter project under `adapters/`, with the declaration of
      `adapters/<name>/infrahub-sync-adapter.json`;
    - `RegistryDeclarationSource` gives a source adapter with no registered version the
      declaration of its `fallback`, as it did before T073.

    Only these two objects change: a new `PackagedDeclarationSource()` reads the Sync package as it
    is. The adapter of such a configuration still has no active version, so the loading step refuses
    its run with `adapter-not-installed` unless the test uses `netbox_runs_without_adapter_row`.

    Mark a test `registered_declarations_only` to keep the rules of a deployment.
    """
    if request.node.get_closest_marker("registered_declarations_only"):
        return
    from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
    from infrahub_sync.product_store.adapter_versions import RegistryDeclarationSource
    from tests.declaration_sources import project_declarations

    declarations: dict[str, AdapterDeclaration | None] = {
        name: PACKAGED_DECLARATIONS.get(name) for name in PACKAGED_DECLARATIONS.names()
    }
    declarations.update(project_declarations())
    monkeypatch.setattr(PACKAGED_DECLARATIONS, "_declarations", MappingProxyType(dict(sorted(declarations.items()))))
    registered_get = RegistryDeclarationSource.get

    def get(source: RegistryDeclarationSource, name: str) -> AdapterDeclaration | None:
        declaration = registered_get(source, name)
        if declaration is None and source.adapter_version is None:
            return source._fallback.get(name)
        return declaration

    monkeypatch.setattr(RegistryDeclarationSource, "get", get)


NETBOX_PROJECT = Path(__file__).parents[1] / "adapters" / "netbox"
NETBOX_PROJECT_MODULE = "infrahub_sync_netbox.adapter"


def _forget_netbox_project() -> None:
    """Remove the modules of the NetBox project from `sys.modules`."""
    for name in [
        name for name in sys.modules if name == "infrahub_sync_netbox" or name.startswith("infrahub_sync_netbox.")
    ]:
        del sys.modules[name]


def netbox_project_module() -> ModuleType:
    """Import the adapter module of the NetBox project, bound to the `pynetbox` that `sys.modules` holds now.

    The module imports `pynetbox` when it is loaded. A test that installs its own stand-in for
    `pynetbox` after an earlier import gets a new import, so that the module uses that stand-in.
    """
    module = sys.modules.get(NETBOX_PROJECT_MODULE)
    if module is not None and getattr(module, "pynetbox", None) is sys.modules.get("pynetbox"):
        return module
    _forget_netbox_project()
    return importlib.import_module(NETBOX_PROJECT_MODULE)


@pytest.fixture
def netbox_runs_without_adapter_row(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run a NetBox configuration whose adapter has no active version with the classes of the NetBox project.

    The loading step refuses such a run with `adapter-not-installed`, and a run takes its
    source classes from its loaded adapter file or, for the Infrahub adapter only, from the Sync
    package (spec 031, T073). Tests of runs that use NetBox only as the example source do not
    register an adapter file. For them, this fixture:

    - lets the loading step return no adapter for a NetBox configuration whose adapter has no
      active version, as it did before T073 for an adapter that had its module in the Sync package;
    - gives the run of such a configuration the classes of
      `adapters/netbox/infrahub_sync_netbox/adapter.py` as its source classes.

    `sys.modules` holds a stand-in for `pynetbox` unless the test installs its own: the Sync
    environment has no `pynetbox`. A test of the loading step itself must not use this fixture.
    Use it in a module with
    `pytestmark = pytest.mark.usefixtures("netbox_runs_without_adapter_row")`.
    """
    from unittest.mock import MagicMock

    from infrahub_sync.adapter_files.loading import AdapterLoadError
    from infrahub_sync.runtime_schema import worker

    try:
        flow: ModuleType | None = importlib.import_module("infrahub_sync.service.flow")
    except ImportError:
        # The Python 3.10 profile has no service extra: a test that reaches the flow skips there.
        flow = None

    if "pynetbox" not in sys.modules:
        driver = ModuleType("pynetbox")
        vars(driver)["api"] = MagicMock(name="pynetbox.api")
        monkeypatch.setitem(sys.modules, "pynetbox", driver)
    # Appended, never first: as the worker appends an unpacked adapter file.
    monkeypatch.setattr(sys, "path", [*sys.path, str(NETBOX_PROJECT)])
    of_sync = worker._source_classes_of_sync
    load = None if flow is None else flow.load_registered_adapter

    def load_registered_adapter(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        assert load is not None
        try:
            return load(*args, **kwargs)
        except AdapterLoadError as error:
            if error.code == "adapter-not-installed" and error.adapter_name == "netbox":
                return None
            raise

    def source_classes_of_sync(adapter: Any) -> tuple[type[Any], type[Any]]:  # noqa: ANN401
        if adapter.name != "netbox" or adapter.adapter:
            return of_sync(adapter)
        module = netbox_project_module()
        return module.NetboxAdapter, module.NetboxModel

    if flow is not None:
        monkeypatch.setattr(flow, "load_registered_adapter", load_registered_adapter)
    monkeypatch.setattr(worker, "_source_classes_of_sync", source_classes_of_sync)
    yield
    _forget_netbox_project()
